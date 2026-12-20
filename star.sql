-- Отдельная база в памяти. Все ключи берутся из текущего снимка учёта.
PRAGMA foreign_keys = ON;

CREATE TABLE dim_category (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
) STRICT;

CREATE TABLE dim_department (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
) STRICT;

CREATE TABLE dim_date (
    open_date TEXT PRIMARY KEY CHECK (date(open_date) IS open_date),
    month     TEXT GENERATED ALWAYS AS (substr(open_date, 1, 7)) STORED
) STRICT;

-- Один факт на заявку, даже если у неё несколько событий.
-- Обе меры известны лишь после закрытия. Ожидание входит в duration_min.
CREATE TABLE fact_ticket (
    ticket_id    INTEGER PRIMARY KEY,
    category_id  INTEGER NOT NULL REFERENCES dim_category(id),
    dept_id      INTEGER NOT NULL REFERENCES dim_department(id),
    open_date    TEXT NOT NULL REFERENCES dim_date(open_date),
    duration_min INTEGER,
    work_min     INTEGER,
    CHECK ((duration_min IS NULL AND work_min IS NULL) OR
           (duration_min IS NOT NULL AND work_min IS NOT NULL
            AND work_min > 0 AND duration_min >= work_min))
) STRICT;
