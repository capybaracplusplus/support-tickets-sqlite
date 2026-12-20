"""Приём двух источников. Все изменения ограничены памятью и временной папкой."""

import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from import_data import load
from main import DATA, make_db


class ImportTest(unittest.TestCase):
    def setUp(self):
        self.conn = make_db()
        self.addCleanup(self.conn.close)

    def modified(self, edit):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = shutil.copytree(DATA / "small", Path(temp.name) / "copy")
        path = folder / "service.json"
        source = json.loads(path.read_text(encoding="utf-8"))
        edit(source)
        path.write_text(json.dumps(source, ensure_ascii=False), encoding="utf-8")
        return folder

    def test_repeat_and_rejected_rows(self):
        first = load(self.conn, DATA)
        self.assertEqual((first["inserted"], first["skipped"], len(first["errors"])), (120, 0, 2))
        self.assertIn("неизвестная категория 999", first["errors"][0])
        self.assertIn("закрытие", first["errors"][1])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM event").fetchone()[0], 315)
        self.assertIsNone(self.conn.execute("SELECT 1 FROM ticket WHERE id IN (121,122)").fetchone())
        before = list(self.conn.iterdump())
        again = load(self.conn, DATA)
        self.assertEqual(again, {"inserted": 0, "skipped": 120, "errors": first["errors"]})
        self.assertEqual(list(self.conn.iterdump()), before)
        self.assertFalse(self.conn.in_transaction)

    def test_changed_history_is_not_overwritten(self):
        load(self.conn, DATA / "small")
        with self.conn:
            self.conn.execute("UPDATE event SET work_min=14 WHERE ticket_id=1 AND state='closed'")
        before = list(self.conn.iterdump())
        result = load(self.conn, DATA / "small")
        self.assertEqual(result["skipped"], 3)
        self.assertIn("конфликт", result["errors"][0])
        self.assertEqual(list(self.conn.iterdump()), before)

    def test_catalog_conflict_is_local(self):
        with self.conn:
            self.conn.execute("INSERT INTO department VALUES (1, 'Другая служба')")
        result = load(self.conn, DATA / "small")
        self.assertEqual(len(result["errors"]), 3)  # Справочник и две зависимые заявки.
        self.assertEqual([r[0] for r in self.conn.execute("SELECT id FROM ticket ORDER BY id")], [2, 4])
        name = self.conn.execute("SELECT name FROM department WHERE id=1").fetchone()[0]
        self.assertEqual(name, "Другая служба")

    def test_invalid_log_values(self):
        def spoil(source):
            rows = source["logs"]
            rows[0]["minutes"] = 31  # От 09:10 до 09:40 только 30 минут.
            rows[1]["operator"] = True
            rows[2]["started"] = "2026-02-30 12:00"
            rows[2]["operator"] = 1

        result = load(self.conn, self.modified(spoil))
        self.assertEqual(len(result["errors"]), 3)
        self.assertEqual([r[0] for r in self.conn.execute("SELECT id FROM ticket")], [4])
        self.assertFalse(self.conn.in_transaction)

    def test_ambiguous_and_missing_links(self):
        def spoil(source):
            logs = source["logs"]
            logs.append(dict(logs[0], minutes=12))  # Две версии SD-0001.
            logs[1]["ref"] = "SD-9999"  # У № 2 нет пары, а у № 9999 нет карточки.

        result = load(self.conn, self.modified(spoil))
        self.assertEqual(result["inserted"], 2)
        self.assertEqual(len(result["errors"]), 4)
        self.assertIn("SD-9999", result["errors"][-1])

    def test_bad_file_keeps_existing_database(self):
        def change_type(source):
            source["logs"].append(dict(source["logs"][0], operator=True))
        result = load(self.conn, self.modified(change_type))
        self.assertEqual(result["inserted"], 3)
        self.assertIsNone(self.conn.execute("SELECT id FROM ticket WHERE id=1").fetchone())
        load(self.conn, DATA / "small")
        before = list(self.conn.iterdump())
        folder = self.modified(lambda source: None)
        path = folder / "service.json"
        path.write_text('{"agents":{"1":"Лев","1":"Илья"}}', encoding="utf-8")
        result = load(self.conn, folder)
        self.assertIn("повтор ключа", result["errors"][0])
        self.assertEqual(list(self.conn.iterdump()), before)
        self.assertFalse(self.conn.in_transaction)

    def test_schema_date_and_work(self):
        load(self.conn, DATA / "small")
        for sql in (
            "UPDATE ticket SET opened_at='2026-02-30 11:00' WHERE id=3",
            "UPDATE event SET work_min=0 WHERE state='closed'",
            "UPDATE event SET work_min=5 WHERE state='new'",
            "UPDATE ticket SET agent_id=1 WHERE id=3",
        ):
            with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError), self.conn:
                self.conn.execute(sql)
