"""Изолированное сравнение плана и времени запроса № 1 без изменения рабочей базы."""

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from statistics import median
from time import perf_counter_ns

from operations import SQL


def measure():
    count = 30000
    params = {"state": "new", "before": "2026-12-02 00:00"}
    with closing(sqlite3.connect(":memory:")) as db:
        # Проекция ticket: условия, порядок, ответ. Нагрузочный набор отделён от основной БД.
        db.execute("CREATE TABLE ticket(id INTEGER PRIMARY KEY, state TEXT, opened_at TEXT) STRICT")
        start = datetime(2026, 12, 1)
        db.executemany("INSERT INTO ticket VALUES (?, ?, ?)", (
            (i + 1, "new" if i % 11 == 0 else ("active" if i % 5 == 0 else "closed"),
             (start + timedelta(minutes=i)).isoformat(" ", timespec="minutes"))
            for i in range(count)))
        db.commit()

        def run():
            plan = [r[3] for r in db.execute("EXPLAIN QUERY PLAN " + SQL[1], params)]
            answer = db.execute(SQL[1], params).fetchall()  # прогрев
            times = []
            for _ in range(7):
                t0 = perf_counter_ns()
                batch = db.execute(SQL[1], params).fetchall()
                times.append((perf_counter_ns() - t0) / 1_000_000)
                if batch != answer:
                    raise RuntimeError("Нестабильный результат запроса.")
            return answer, dict(plan=plan, ms=times, median_ms=median(times))

        first, no_index = run()
        db.execute("CREATE INDEX ix_queue ON ticket(state, opened_at)")
        second, indexed = run()
        if first != second or len(first) != 131:
            raise RuntimeError("Не совпали ответы или ожидаемый размер очереди.")
        return dict(sqlite=sqlite3.sqlite_version, rows=count, params=params,
                    matched=len(first), identical=True, no_index=no_index, indexed=indexed)
