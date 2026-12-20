"""Сравнение витрины с результатами ручного счёта для четырёх заявок."""

import json
import unittest

import analytics
import import_data
from main import DATA, make_db


class AnalyticsTest(unittest.TestCase):
    def setUp(self):
        self.conn = make_db()
        self.addCleanup(self.conn.close)

    def test_small(self):
        import_data.load(self.conn, DATA / "small")
        before = list(self.conn.iterdump())
        report = analytics.build(self.conn)
        self.assertEqual(list(self.conn.iterdump()), before)
        self.assertEqual(json.loads(json.dumps(report)), report)
        totals = {
            "tickets": 4, "closed": 2, "unfinished": 2,
            "duration_min": 120, "work_min": 45, "avg_duration_min": 60.0,
        }
        self.assertEqual(report["totals"], totals)
        check = report["reconciliation"]
        self.assertTrue(check["ok"])
        self.assertEqual(check["distinct_tickets"], 4)
        self.assertEqual(check["joined"], totals)
        self.assertEqual(check["facts"], totals)
        for field in ("tickets", "duration_min", "work_min"):
            self.assertEqual(check["source"][field], totals[field])
        self.assertEqual(report["by_open_date"], [{"open_date": "2026-12-01", **totals}])

        # Сеть: 40 и 80 минут, третья заявка ещё не решена. (40 + 80) / 2 = 60.
        self.assertEqual(report["by_category"], [
            {"category": "Сеть", **totals, "tickets": 3, "unfinished": 1},
            {"category": "Почта", "tickets": 1, "closed": 0, "unfinished": 1,
             "duration_min": None, "work_min": None, "avg_duration_min": None},
            {"category": "Печать", "tickets": 0, "closed": 0, "unfinished": 0,
             "duration_min": None, "work_min": None, "avg_duration_min": None},
        ])
        self.assertEqual(
            [(r["tickets"], r["closed"], r["duration_min"], r["work_min"])
             for r in report["by_department"]],
            [(2, 1, 40, 15), (2, 1, 80, 30)],
        )

    def test_empty(self):
        report = analytics.build(self.conn)
        self.assertEqual(report["by_open_date"], [])
        self.assertEqual(report["reconciliation"]["distinct_tickets"], 0)
        self.assertEqual(report["totals"], {
            "tickets": 0, "closed": 0, "unfinished": 0,
            "duration_min": None, "work_min": None, "avg_duration_min": None,
        })
