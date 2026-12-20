"""Отдельная аналитическая база. Входное соединение используется только для чтения."""

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# Фильтр в ON оставляет заявку в выборке, даже если закрытия ещё нет.
# Ключ event(ticket_id, state) допускает не более одного совпадения.
EXTRACT = """
    SELECT t.id, t.category_id, t.dept_id, date(t.opened_at),
           CAST(round((julianday(e.happened_at) - julianday(t.opened_at))
                      * 1440) AS INTEGER),
           e.work_min
    FROM ticket AS t
    LEFT JOIN event AS e ON e.ticket_id = t.id AND e.state = ?
"""

# После LEFT JOIN пустая группа даёт COUNT(*) = 1, поэтому считаем ключи.
# Для пустой группы и для группы без закрытий суммы и среднее равны NULL.
MEASURES = """
    COUNT(f.ticket_id) AS tickets,
    COUNT(f.duration_min) AS closed,
    COUNT(f.ticket_id) - COUNT(f.duration_min) AS unfinished,
    SUM(f.duration_min) AS duration_min,
    SUM(f.work_min) AS work_min,
    ROUND(1.0 * SUM(f.duration_min) / NULLIF(COUNT(f.duration_min), 0), 2)
        AS avg_duration_min
"""

# Во все три запроса подставляется один и тот же неизменный список выражений.
REPORTS = {
    "by_category": f"""
        SELECT c.name AS category, {MEASURES}
        FROM dim_category AS c
        LEFT JOIN fact_ticket AS f ON f.category_id = c.id
        GROUP BY c.id, c.name ORDER BY c.id
    """,
    "by_open_date": f"""
        SELECT d.open_date, {MEASURES}
        FROM dim_date AS d
        LEFT JOIN fact_ticket AS f ON f.open_date = d.open_date
        GROUP BY d.open_date ORDER BY d.open_date
    """,
    "by_department": f"""
        SELECT d.name AS department, {MEASURES}
        FROM dim_department AS d
        LEFT JOIN fact_ticket AS f ON f.dept_id = d.id
        GROUP BY d.id, d.name ORDER BY d.id
    """,
}


def _source_totals(conn):
    """Независимая сверка без JOIN. Одно закрытие снимает один ключ из словаря."""
    tickets = conn.execute("SELECT COUNT(*) FROM ticket").fetchone()[0]
    opened = dict(conn.execute(
        "SELECT id, opened_at FROM ticket WHERE state = ?", ("closed",)
    ))
    closed = len(opened)
    duration = work = 0
    for key, end, minutes in conn.execute(
        "SELECT ticket_id, happened_at, work_min FROM event WHERE state = ?", ("closed",)
    ):
        if key not in opened:
            raise ValueError(f"Лишнее событие закрытия заявки {key}")
        delta = datetime.fromisoformat(end) - datetime.fromisoformat(opened.pop(key))
        duration += int(delta.total_seconds() // 60)
        work += minutes
    if opened:
        raise ValueError(f"Нет события закрытия для заявок {sorted(opened)}")
    return {
        "tickets": tickets, "closed": closed, "unfinished": tickets - closed,
        "duration_min": duration if closed else None,
        "work_min": work if closed else None,
    }


def _load(conn, star):
    star.executemany("INSERT INTO dim_category VALUES (?, ?)",
                     conn.execute("SELECT id, name FROM category"))
    star.executemany("INSERT INTO dim_department VALUES (?, ?)",
                     conn.execute("SELECT id, name FROM department"))
    star.executemany("INSERT INTO dim_date(open_date) VALUES (?)",
                     conn.execute("SELECT DISTINCT date(opened_at) FROM ticket"))
    star.executemany("INSERT INTO fact_ticket VALUES (?, ?, ?, ?, ?, ?)",
                     conn.execute(EXTRACT, ("closed",)))


def build(conn: sqlite3.Connection) -> dict:
    """Вернуть три среза и сверку. Обе меры относим к дате открытия заявки."""
    with closing(sqlite3.connect(":memory:")) as star:
        star.row_factory = sqlite3.Row
        star.executescript((ROOT / "star.sql").read_text(encoding="utf-8"))
        # Все чтения относятся к одному снимку. Внешняя транзакция остаётся у вызывающего.
        conn.execute("SAVEPOINT read_analytics")
        try:
            source = _source_totals(conn)
            _load(conn, star)
        finally:
            conn.execute("RELEASE read_analytics")

        totals = dict(star.execute(f"SELECT {MEASURES} FROM fact_ticket AS f").fetchone())
        joined = dict(star.execute(f"""
            SELECT COUNT(DISTINCT f.ticket_id) AS distinct_tickets, {MEASURES}
            FROM fact_ticket AS f
            JOIN dim_category AS c ON c.id = f.category_id
            JOIN dim_department AS d ON d.id = f.dept_id
            JOIN dim_date AS dt ON dt.open_date = f.open_date
        """).fetchone())
        distinct = joined.pop("distinct_tickets")
        if (distinct != source["tickets"] or joined != totals
                or any(totals[key] != value for key, value in source.items())):
            raise ValueError("Сверка исходных данных, фактов и соединения не пройдена")

        result = {key: [dict(row) for row in star.execute(sql)]
                  for key, sql in REPORTS.items()}
        result["totals"] = totals
        result["reconciliation"] = {
            "source": source, "facts": totals, "joined": joined,
            "distinct_tickets": distinct, "ok": True,
        }
        return result
