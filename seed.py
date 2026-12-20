"""Два воспроизводимых учебных набора. Все имена и обращения вымышлены."""

import csv
import json
from datetime import datetime, timedelta
from pathlib import Path
from random import Random

ROOT = Path(__file__).resolve().parent
DEPARTMENTS = ["Бухгалтерия", "Склад", "Отдел кадров", "Отдел продаж", "Снабжение", "Логистика"]
CATEGORIES = ["Сеть", "Почта", "Печать", "Учётные записи", "Оборудование", "Телефония"]
AGENTS = ["Анна Лебедева", "Илья Волков", "Олег Орлов", "Вера Зимина", "Лев Громов"]
SUBJECTS = {
    1: ["Пропало соединение с сетью", "Не подключается VPN", "Обрывается Wi-Fi"],
    2: ["Письма остаются в исходящих", "Не приходят уведомления", "Не открывается общий ящик"],
    3: ["Зависла очередь печати", "Принтер печатает полосами", "Компьютер не видит принтер"],
    4: ["Нужен доступ к общей папке", "Заблокирована учётная запись", "Не входит в личный кабинет"],
    5: ["Мигает монитор", "Сканер не включается", "Не работает клавиатура"],
}


def make_data(folder, small=False):
    """Формируем карточки из реестра и отдельный журнал работы специалистов."""
    folder.mkdir(parents=True, exist_ok=True)
    records, logs = [], []

    def add(number, title, department, category, opened, operator=None,
            delay=None, duration=None, minutes=None):
        def stamp(offset):
            return (opened + timedelta(minutes=offset)).strftime("%Y-%m-%d %H:%M")

        records.append((number, title, department, category, stamp(0)))
        logs.append({
            "ref": f"SD-{number:04d}",
            "operator": operator,
            "started": stamp(delay) if delay is not None else None,
            "finished": stamp(duration) if duration is not None else None,
            "minutes": minutes,
        })

    day = datetime(2026, 12, 1)
    add(1, "Не подключается VPN", 1, 1, day.replace(hour=9), 1, 10, 40, 15)
    add(2, "Нет доступа к сетевому диску", 2, 1, day.replace(hour=10), 2, 10, 80, 30)
    add(3, "Обрывается Wi-Fi", 1, 1, day.replace(hour=11))
    add(4, "Не открывается общий ящик", 2, 2, day.replace(hour=12), 1, 10)

    if not small:
        rng = Random(20261201)
        # Первые четыре обращения совпадают с малым примером.
        for number in range(5, 121):
            index = number - 1
            opened = day + timedelta(days=index // 8, hours=9 + index % 8,
                                     minutes=rng.randrange(45))
            category = rng.randint(1, 5)  # «Телефония» пока без обращений.
            base = (number, rng.choice(SUBJECTS[category]), rng.randint(1, 6), category, opened)
            if number % 11 == 0:
                add(*base)
            else:
                operator, delay = rng.randint(1, 5), rng.randint(2, 35)
                if number % 5 == 0:
                    add(*base, operator, delay)
                else:
                    worked = rng.randint(5, (65, 40, 55, 30, 95)[category - 1])
                    elapsed = delay + worked + rng.randint(0, 60)
                    add(*base, operator, delay, elapsed, worked)

        # Два независимых дефекта источников для проверки журнала ошибок.
        end = day + timedelta(days=15, hours=12)
        add(121, "Проверить розетку", 1, 999, end)
        add(122, "Не работает мышь", 2, 5, end, 2, 25, 10, 5)

    def labels(names, count):
        return dict(enumerate(names[:count] if small else names, start=1))

    with (folder / "tickets.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["number", "title", "department", "category", "registered"])
        writer.writerows(records)
    service = {
        "departments": labels(DEPARTMENTS, 2),
        "categories": labels(CATEGORIES, 3),
        "agents": labels(AGENTS, 2),
        "logs": logs,
    }
    (folder / "service.json").write_text(
        json.dumps(service, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    make_data(ROOT / "data")
    make_data(ROOT / "data" / "small", small=True)
    print("Созданы data/ и data/small/ (tickets.csv и service.json).")
