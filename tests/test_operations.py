"""Проверка предметных ограничений и конкретных ответов на четырёх заявках."""

import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import analytics
import benchmark
from import_data import load
from main import DATA, make_db, snapshot
from operations import DemoFailure, export_json, query, transition


class TicketTest(unittest.TestCase):
    def setUp(self):
        self.db = make_db()
        self.addCleanup(self.db.close)
        self.assertEqual(load(self.db, DATA / "small"),
                         {"inserted": 4, "skipped": 0, "errors": []})

    def test_composite_key(self):
        with self.assertRaises(sqlite3.IntegrityError), self.db:
            self.db.execute("INSERT INTO event VALUES (3,'new','2026-12-01 11:10',0)")

    def test_foreign_key(self):
        with self.assertRaises(sqlite3.IntegrityError):
            transition(self.db, 3, "active", "2026-12-01 11:05", agent=99)
        self.assertEqual(snapshot(self.db, 3)[0]["state"], "new")

    def test_invalid_state(self):
        with self.assertRaises(sqlite3.IntegrityError), self.db:
            self.db.execute("UPDATE ticket SET state='lost' WHERE id=2")

    def test_three_answers(self):
        self.assertEqual(query(self.db, 1), [{"id": 3, "opened_at": "2026-12-01 11:00"}])
        self.assertEqual(query(self.db, 4), [
            {"id": 1, "agent": "Анна Лебедева"}, {"id": 2, "agent": "Илья Волков"},
            {"id": 3, "agent": None}])
        self.assertEqual(query(self.db, 9), [{"id": 3, "name": "Печать"}])

    def test_boundary_and_empty(self):
        self.assertEqual(query(self.db, 1, before="2026-12-01 11:00"), [])
        with self.assertRaises(ValueError):
            query(self.db, 1, before="2026-12-01 9:00")
        self.assertEqual(query(self.db, 3, ticket=999), [])
        self.assertEqual(query(self.db, 7)[2], dict(category="Печать", closed=0,
                                                   unfinished=0, avg_min=None))

    def test_remaining_queries(self):
        self.assertEqual([r["id"] for r in query(self.db, 2)], [1, 3])
        self.assertEqual(query(self.db, 3)[0]["department"], "Бухгалтерия")
        self.assertEqual([r["state"] for r in query(self.db, 5)], ["new", "active", "closed"])
        self.assertEqual([r["unfinished"] for r in query(self.db, 6)], [1, 1])
        self.assertEqual([r["avg_min"] for r in query(self.db, 7)], [60, None, None])
        self.assertEqual([r["work_min"] for r in query(self.db, 8)], [15, 30])
        self.assertEqual(query(self.db, 10), [{"id": 1, "name": "Анна Лебедева"}])

    def test_rollback(self):
        before = snapshot(self.db, 3)
        with self.assertRaises(DemoFailure):
            transition(self.db, 3, "active", "2026-12-01 11:10", agent=1, fail=True)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(snapshot(self.db, 3), before)

    def test_complete_cycle(self):
        transition(self.db, 3, "active", "2026-12-01 11:00", agent=2)
        transition(self.db, 3, "closed", "2026-12-01 11:30", work=20)
        card, log = snapshot(self.db, 3)
        self.assertEqual((card["state"], card["agent_id"]), ("closed", 2))
        self.assertEqual([e["state"] for e in log], ["new", "active", "closed"])
        self.assertEqual(query(self.db, 7)[0]["avg_min"], 50)
        self.assertEqual(analytics.build(self.db)["totals"]["work_min"], 65)

    def test_wrong_order_and_minutes(self):
        for ticket, target, at, params in [
            (3, "closed", "11:20", {"work": 1}), (1, "active", "11:00", {"agent": 2}),
            (4, "closed", "12:24", {"work": 15}), (4, "closed", "12:10", {"work": 1}),
            (3, "active", "10:59", {"agent": 1}), (3, "active", "11:01", {})]:
            with self.subTest(ticket=ticket, at=at):
                old = snapshot(self.db, ticket)
                with self.assertRaises(ValueError):
                    transition(self.db, ticket, target, "2026-12-01 " + at, **params)
                self.assertEqual(snapshot(self.db, ticket), old)

    def test_export_and_reinsert(self):
        with TemporaryDirectory() as tmp:
            fragment = export_json(self.db, Path(tmp) / "fragment.json", 4)
            self.assertIsNone(fragment["ticket"][2]["agent_id"])
            self.assertIs(type(fragment["ticket"][2]["id"]), int)
            restored = make_db()
            self.addCleanup(restored.close)
            with restored:
                for table, rows in fragment.items():
                    for row in rows:
                        marks = ",".join("?" for _ in row)
                        restored.execute(f"INSERT INTO {table} VALUES ({marks})", tuple(row.values()))
            self.assertEqual(restored.execute("PRAGMA foreign_key_check").fetchall(), [])
            for i in range(1, 5):
                self.assertEqual(snapshot(restored, i), snapshot(self.db, i))

    def test_analytics_and_sql_match(self):
        db = make_db()
        self.addCleanup(db.close)
        load(db, DATA)
        report = analytics.build(db)
        self.assertEqual(report["reconciliation"]["distinct_tickets"], 120)
        self.assertEqual(report["totals"], dict(tickets=120, closed=86, unfinished=34,
                                                 duration_min=7117, work_min=2716,
                                                 avg_duration_min=82.76))
        for a, b in zip(report["by_category"], query(db, 7), strict=True):
            self.assertEqual((a["category"], a["closed"], a["unfinished"], a["avg_duration_min"]),
                             tuple(b.values()))

    def test_benchmark(self):
        result = benchmark.measure()
        self.assertTrue(result["identical"])
        self.assertEqual(result["matched"], 131)
        for key in ["no_index", "indexed"]:
            self.assertEqual(len(result[key]["ms"]), 7)
