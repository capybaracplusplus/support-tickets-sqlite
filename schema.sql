-- Для каждого нового соединения приложение также включает внешние ключи.
PRAGMA foreign_keys = ON;

CREATE TABLE department (
    id   INTEGER PRIMARY KEY CHECK (id > 0),
    name TEXT NOT NULL UNIQUE CHECK (length(trim(name)) > 0)
) STRICT;

CREATE TABLE category (
    id   INTEGER PRIMARY KEY CHECK (id > 0),
    name TEXT NOT NULL UNIQUE CHECK (length(trim(name)) > 0)
) STRICT;

CREATE TABLE agent (
    id   INTEGER PRIMARY KEY CHECK (id > 0),
    name TEXT NOT NULL UNIQUE CHECK (length(trim(name)) > 0)
) STRICT;

CREATE TABLE ticket (
    id          INTEGER PRIMARY KEY CHECK (id > 0),
    subject     TEXT NOT NULL CHECK (length(trim(subject)) > 0),
    dept_id     INTEGER NOT NULL REFERENCES department(id),
    category_id INTEGER NOT NULL REFERENCES category(id),
    agent_id    INTEGER REFERENCES agent(id),
    opened_at   TEXT NOT NULL,
    state       TEXT NOT NULL CHECK (state IN ('new', 'active', 'closed')),
    CHECK ((state = 'new') = (agent_id IS NULL)),
    -- Модификатор нормализует дату. IS отвергает и нераспознанные строки.
    CHECK (substr(opened_at, 1, 4) <> '0000'
           AND strftime('%Y-%m-%d %H:%M', opened_at, '+0 minutes') IS opened_at)
) STRICT;

CREATE TABLE event (
    ticket_id   INTEGER NOT NULL REFERENCES ticket(id),
    state       TEXT NOT NULL CHECK (state IN ('new', 'active', 'closed')),
    happened_at TEXT NOT NULL,
    work_min    INTEGER NOT NULL,
    PRIMARY KEY (ticket_id, state),
    CHECK (substr(happened_at, 1, 4) <> '0000'
           AND strftime('%Y-%m-%d %H:%M', happened_at, '+0 minutes') IS happened_at),
    CHECK ((state = 'closed' AND work_min > 0)
        OR (state <> 'closed' AND work_min = 0))
) STRICT;

CREATE INDEX ix_queue ON ticket(state, opened_at);
