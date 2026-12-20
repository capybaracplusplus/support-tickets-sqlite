"""Объединение реестра заявок и журнала поддержки по номеру обращения."""

import csv
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path

FIELDS = ["number", "title", "department", "category", "registered"]


def unique_fields(pairs):
    """По умолчанию json.loads молча оставляет последнее значение повторного ключа."""
    record = {}
    for key, value in pairs:
        if key in record:
            raise ValueError(f"повтор ключа {key!r} в объекте service.json")
        record[key] = value
    return record


def positive(value, name):
    """JSON передаёт целые как числа. true и 1.0 идентификаторами не считаются."""
    if type(value) is not int or not 1 <= value <= 2**63 - 1:
        raise ValueError(f"{name}: ожидается положительное целое число SQLite")
    return value


def code(text, name):
    """В CSV и в ключах словарей JSON идентификатор представлен строкой."""
    if not isinstance(text, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", text):
        raise ValueError(f"{name}: неверный номер")
    return positive(int(text), name)


def timestamp(value, name):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d", value):
        raise ValueError(f"{name}: нужен формат ГГГГ-ММ-ДД ЧЧ:ММ")
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{name}: неверная дата или время") from exc


def catalog(conn, table, names, errors):
    """Возвращает только успешно сверенные ссылки текущей поставки."""
    accepted = set()
    for key, name in names.items():
        try:
            identifier = code(key, table)
            if not isinstance(name, str) or not name.strip():
                raise ValueError("пустое или неверное имя")
            name = name.strip()
            # Имена таблиц заданы в load, все значения передаются параметрами.
            old = conn.execute(f"SELECT name FROM {table} WHERE id=?", (identifier,)).fetchone()
            if old is None:
                conn.execute(f"INSERT INTO {table}(id,name) VALUES (?,?)", (identifier, name))
            elif old[0] != name:
                raise ValueError("конфликт имени с базой")
            accepted.add(identifier)
        except (ValueError, sqlite3.IntegrityError) as exc:
            errors.append(f"service.json, {table}[{key}]: {exc}")
    return accepted


def index_logs(logs, errors):
    """Отклоняем противоречивые версии журнала, даже если одна из них верна."""
    by_number = {}
    for position, entry in enumerate(logs):
        try:
            ref = entry.get("ref") if isinstance(entry, dict) else None
            if not isinstance(ref, str) or not re.fullmatch(r"SD-[0-9]{4,19}", ref):
                raise ValueError("неверный ref")
            number = positive(int(ref[3:]), "ref")
            # JSON различает 1, 1.0 и true, даже когда Python считает их равными.
            if (number in by_number and
                    json.dumps(by_number[number], sort_keys=True) != json.dumps(entry, sort_keys=True)):
                by_number[number] = None
                raise ValueError(f"разные записи {ref}")
            by_number[number] = entry
        except ValueError as exc:
            errors.append(f"service.json, logs[{position}]: {exc}")
    return by_number


def prepare(row, number, log, refs):
    if None in row or None in row.values() or not row["title"].strip():
        raise ValueError("нарушена структура CSV или пустая тема")
    if not {"operator", "started", "finished", "minutes"} <= log.keys():
        raise ValueError("неполная запись service.json")
    dept = code(row["department"], "department")
    category = code(row["category"], "category")
    agent = log["operator"]
    if dept not in refs["department"]:
        raise ValueError(f"неизвестное подразделение {dept}")
    if category not in refs["category"]:
        raise ValueError(f"неизвестная категория {category}")

    opened = timestamp(row["registered"], "registered")
    events = [(number, "new", row["registered"], 0)]
    started, finished, minutes = log["started"], log["finished"], log["minutes"]
    if started is None:
        if agent is not None or finished is not None or minutes is not None:
            raise ValueError("без начала работы нельзя задать исполнителя, закрытие или затраты")
    else:
        if positive(agent, "operator") not in refs["agent"]:
            raise ValueError(f"неизвестный исполнитель {agent}")
        active = timestamp(started, "started")
        if active < opened:
            raise ValueError("начало работы раньше регистрации")
        events.append((number, "active", started, 0))
        if finished is None:
            if minutes is not None:
                raise ValueError("затраты допустимы только при закрытии")
        else:
            elapsed = (timestamp(finished, "finished") - active).total_seconds() // 60
            if elapsed <= 0:
                raise ValueError("закрытие должно быть позже начала работы")
            if positive(minutes, "minutes") > elapsed:
                raise ValueError("затраты превышают время в работе")
            events.append((number, "closed", finished, minutes))

    ticket = (number, row["title"].strip(), dept, category, agent, row["registered"], events[-1][1])
    return ticket, events


def store(conn, ticket, events):
    existing = conn.execute("SELECT * FROM ticket WHERE id=?", (ticket[0],)).fetchone()
    if existing is not None:
        history = conn.execute("SELECT * FROM event WHERE ticket_id=?", (ticket[0],))
        if tuple(existing) != ticket or set(map(tuple, history)) != set(events):
            raise ValueError("конфликт с карточкой или историей в базе")
        return "skipped"

    # Ошибка в любом событии отменяет также вставку карточки этой заявки.
    conn.execute("SAVEPOINT one_ticket")
    try:
        conn.execute("INSERT INTO ticket VALUES (?, ?, ?, ?, ?, ?, ?)", ticket)
        conn.executemany("INSERT INTO event VALUES (?, ?, ?, ?)", events)
    except sqlite3.IntegrityError:
        conn.execute("ROLLBACK TO one_ticket")
        raise
    finally:
        conn.execute("RELEASE one_ticket")
    return "inserted"


def load(conn: sqlite3.Connection, folder: Path) -> dict:
    """Считаем только заявки. Ошибки файлов и записей возвращаем для журнала."""
    errors = []
    result = {"inserted": 0, "skipped": 0, "errors": errors}
    try:
        source = json.loads((folder / "service.json").read_text(encoding="utf-8-sig"),
                            object_pairs_hook=unique_fields)
        if (not isinstance(source, dict) or not isinstance(source.get("logs"), list)
                or any(not isinstance(source.get(k), dict)
                       for k in ("departments", "categories", "agents"))):
            raise ValueError("неверная структура service.json")
        with (folder / "tickets.csv").open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            if reader.fieldnames != FIELDS:
                raise ValueError("неверный заголовок tickets.csv")
            rows = [(reader.line_num, row) for row in reader]
    except (OSError, ValueError, csv.Error) as exc:
        errors.append(f"Ошибка чтения источников: {exc}")
        return result

    logs = index_logs(source["logs"], errors)
    seen = set()
    with conn:
        conn.execute("BEGIN")
        refs = {
            "department": catalog(conn, "department", source["departments"], errors),
            "category": catalog(conn, "category", source["categories"], errors),
            "agent": catalog(conn, "agent", source["agents"], errors),
        }
        for line, row in rows:
            try:
                number = code(row["number"], "number")
                seen.add(number)
                if logs.get(number) is None:
                    raise ValueError("нет однозначной записи в service.json")
                ticket, events = prepare(row, number, logs[number], refs)
                result[store(conn, ticket, events)] += 1
            except (ValueError, sqlite3.IntegrityError) as exc:
                errors.append(f"tickets.csv:{line}, заявка {row['number']}: {exc}")
    for number in sorted(logs.keys() - seen):
        errors.append(f"service.json, SD-{number:04d}: нет строки в tickets.csv")
    return result
