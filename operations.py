"""Именованные параметры SQL, операции над заявкой и выгрузка фрагмента."""

import json
import re
from datetime import datetime
from pathlib import Path

SOURCE = Path(__file__).with_name("queries.sql").read_text(encoding="utf-8")
BLOCKS = re.split(r"^-- (\d{2})\. ", SOURCE, flags=re.MULTILINE)
SQL, LABELS = {}, {}
for key, block in zip(BLOCKS[1::2], BLOCKS[2::2]):
    title, statement = block.strip().split("\n", 1)
    SQL[int(key)] = statement
    LABELS[int(key)] = title

DEFAULTS = dict(state="new", before="2026-12-02 00:00", dept=1, ticket=1, category=1)


def query(conn, number, **params):
    """Получить список словарей. Операции записи доступны только через transition."""
    if number not in range(1, 11):
        raise ValueError("Для чтения выберите запрос от 1 до 10.")
    values = DEFAULTS | params
    if number == 1:
        timestamp(values["before"])
        if values["state"] not in ("new", "active", "closed"):
            raise ValueError("Ожидается new, active или closed.")
    return [dict(row) for row in conn.execute(SQL[number], values)]


def timestamp(text):
    value = datetime.fromisoformat(text)
    if value.tzinfo or value.isoformat(" ", timespec="minutes") != text:
        raise ValueError("Укажите местное время в формате ГГГГ-ММ-ДД ЧЧ:ММ.")
    return value


class DemoFailure(RuntimeError):
    """Контрольный сбой после UPDATE, до INSERT."""


def transition(conn, ticket, target, at, *, agent=None, work=0, fail=False):
    """Сменить статус и сохранить событие как одну операцию."""
    moment = timestamp(at)
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("""
            SELECT t.state, t.agent_id, e.happened_at
            FROM ticket t JOIN event e ON e.ticket_id=t.id AND e.state=t.state
            WHERE t.id=?
        """, (ticket,)).fetchone()
        if row is None:
            raise ValueError("Заявка или её текущее событие не найдены.")
        previous = row["state"]
        elapsed = (moment - timestamp(row["happened_at"])).total_seconds() // 60
        if elapsed < 0:
            raise ValueError("Событие предшествует предыдущему.")
        if (previous, target) == ("new", "active"):
            if agent is None or work != 0:
                raise ValueError("Для назначения нужен исполнитель. Труд учитывается при закрытии.")
        elif (previous, target) == ("active", "closed"):
            if agent is not None or type(work) is not int or not 1 <= work <= elapsed:
                raise ValueError("При закрытии укажите труд от 1 до числа минут в работе, без смены исполнителя.")
            agent = row["agent_id"]
        else:
            raise ValueError(f"Недопустимый переход {previous} → {target}.")
        fields = dict(ticket=ticket, previous=previous, target=target, at=at, agent=agent, work=work)
        if conn.execute(SQL[11], fields).rowcount != 1:
            raise ValueError("Изменить состояние не удалось.")
        if fail:
            raise DemoFailure("Искусственная ошибка между UPDATE и INSERT.")
        conn.execute(SQL[12], fields)


def export_json(conn, path, limit=4):
    """Первые N карточек, их события и полные справочники. Проверка обратного чтения."""
    if limit < 1:
        raise ValueError("Размер фрагмента должен быть положительным.")
    def rows(sql, args=()):
        return [dict(row) for row in conn.execute(sql, args)]

    bundle = {
        "department": rows("SELECT * FROM department ORDER BY id"),
        "category": rows("SELECT * FROM category ORDER BY id"),
        "agent": rows("SELECT * FROM agent ORDER BY id"),
        "ticket": rows("SELECT * FROM ticket ORDER BY id LIMIT ?", (limit,)),
        "event": rows("""SELECT * FROM event
                         WHERE ticket_id IN (SELECT id FROM ticket ORDER BY id LIMIT ?)
                         ORDER BY ticket_id, happened_at, state DESC""", (limit,)),
    }
    path.write_text(json.dumps(bundle, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    decoded = json.loads(path.read_text(encoding="utf-8"))
    if decoded != bundle:
        raise ValueError("Фрагмент изменился при обратном чтении.")
    return decoded
