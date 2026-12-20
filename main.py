"""Учебный журнал поддержки. Запуск без параметров показывает малый пример."""

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import analytics
import benchmark
import import_data
from operations import DEFAULTS, LABELS, DemoFailure, export_json, query, transition

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
OUT = ROOT / "results"
DB = OUT / "support.db"
TABLES = ("department", "category", "agent", "ticket", "event")


def make_db(path=":memory:"):
    """Создать новую базу или подключиться к уже загруженной."""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if not conn.execute("SELECT 1 FROM sqlite_schema WHERE type='table'").fetchone():
        conn.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))
    return conn


def show(rows):
    if not rows:
        print("Нет строк.")
        return
    print("  |  ".join(rows[0]))
    for row in rows:
        print("  |  ".join("NULL" if v is None else str(v) for v in row.values()))


def save(name, value):
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Записано:", "results/" + name)


def snapshot(conn, ticket):
    row = conn.execute("SELECT * FROM ticket WHERE id=?", (ticket,)).fetchone()
    return dict(row), query(conn, 5, ticket=ticket)


def demo():
    """Доказательство отката на копии малого примера. Рабочий файл не открывается."""
    with closing(make_db()) as conn:
        result = import_data.load(conn, DATA / "small")
        if result["errors"] or result["inserted"] != 4:
            raise ValueError(f"Проверьте малый набор: {result}")
        print("Малый пример в памяти. Четыре заявки. Запрос № 7.")
        show(query(conn, 7))
        print("Сеть: (40 + 80) / 2 = 60 минут. Заявка № 3 пока открыта.")
        initial = snapshot(conn, 3)
        print("\nДо изменения: № 3,", initial[0]["state"], "• событий:", len(initial[1]))
        try:
            transition(conn, 3, "active", "2026-12-01 11:10", agent=1, fail=True)
        except DemoFailure as exc:
            print(exc)
        restored = snapshot(conn, 3)
        if restored != initial:
            raise RuntimeError("Откат не восстановил карточку и журнал.")
        print("Откат подтверждён: № 3,", restored[0]["state"], "• событий:", len(restored[1]))
        transition(conn, 3, "active", "2026-12-01 11:10", agent=1)
        print("\nУспешное назначение исполнителя № 1. История заявки № 3:")
        show(query(conn, 5, ticket=3))
        print("Демонстрация завершена. Рабочая база не изменилась.")


def parse():
    cli = argparse.ArgumentParser(description="Управление заявками технической поддержки")
    sub = cli.add_subparsers(dest="action")
    sub.add_parser("demo", help="показать расчёт, откат и успешную операцию в памяти")
    sub.add_parser("load", help="создать или дополнить results/support.db из data/")
    sub.add_parser("analytics", help="построить аналитический отчёт")
    sub.add_parser("export", help="выгрузить четыре карточки, справочники и журнал")
    sub.add_parser("benchmark", help="сравнить два плана запроса № 1")
    q = sub.add_parser("query", help="выполнить один из десяти запросов")
    q.add_argument("number", type=int, choices=range(1, 11))
    q.add_argument("--small", action="store_true", help="использовать малый набор в памяти")
    for key, default in DEFAULTS.items():
        q.add_argument("--" + key, type=type(default), default=default)
    p = sub.add_parser("activate", help="назначить специалиста на новую заявку")
    p.add_argument("ticket", type=int)
    p.add_argument("agent", type=int)
    p.add_argument("time", help="ГГГГ-ММ-ДД ЧЧ:ММ")
    p = sub.add_parser("close", help="закрыть заявку в работе")
    p.add_argument("ticket", type=int)
    p.add_argument("minutes", type=int)
    p.add_argument("time", help="ГГГГ-ММ-ДД ЧЧ:ММ")
    return cli.parse_args()


def run(args):
    if sqlite3.sqlite_version_info < (3, 37):
        raise RuntimeError("Для таблиц STRICT требуется SQLite 3.37 или новее.")
    if args.action in (None, "demo"):
        demo()
        return
    OUT.mkdir(exist_ok=True)
    if args.action == "benchmark":
        data = benchmark.measure()
        for case in ("no_index", "indexed"):
            print(*data[case]["plan"], "• медиана, мс:", data[case]["median_ms"])
        print("Строк в каждом ответе:", data["matched"], "• совпадение:", data["identical"])
        save("index.json", data)
        return
    small = getattr(args, "small", False)
    if not small and args.action != "load" and not DB.exists():
        raise ValueError("Сначала выполните python3 main.py load.")
    with closing(make_db(":memory:" if small else DB)) as conn:
        if small:
            rec = import_data.load(conn, DATA / "small")
            if rec["errors"]:
                raise ValueError(rec["errors"])
        if args.action == "load":
            rec = import_data.load(conn, DATA)
            errors = rec["errors"]
            (OUT / "errors.txt").write_text("".join(e + "\n" for e in errors), encoding="utf-8")
            print("Добавлено:", rec["inserted"], "• без изменений:", rec["skipped"],
                  "• сообщений об ошибках:", len(errors), "• журнал: results/errors.txt")
            counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}
            print(counts, "• итого:", sum(counts.values()))
            if errors and not rec["inserted"] and not rec["skipped"]:
                raise ValueError("Нет принятых записей. " + errors[0])
        elif args.action == "query":
            print(f"№ {args.number}.", LABELS[args.number])
            show(query(conn, args.number, **{k: getattr(args, k) for k in DEFAULTS}))
        elif args.action == "export":
            data = export_json(conn, OUT / "fragment.json")
            print("results/fragment.json совпал после чтения. Заявок:", len(data["ticket"]),
                  "• событий:", len(data["event"]))
        elif args.action == "analytics":
            data = analytics.build(conn)
            show(data["by_category"])
            print("Итого:", data["totals"])
            print("Сверка с исходными таблицами:", data["reconciliation"]["ok"])
            save("analytics.json", data)
        elif args.action in ("activate", "close"):
            if args.action == "activate":
                transition(conn, args.ticket, "active", args.time, agent=args.agent)
            else:
                transition(conn, args.ticket, "closed", args.time, work=args.minutes)
            show(query(conn, 5, ticket=args.ticket))


if __name__ == "__main__":
    try:
        run(parse())
    except (ValueError, OverflowError, sqlite3.Error, OSError, RuntimeError) as exc:
        sys.exit(f"Ошибка: {exc}")
