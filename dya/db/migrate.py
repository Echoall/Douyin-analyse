import sqlite3
from pathlib import Path


def connect(path: Path | str, *, check_same_thread: bool = True) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    connection = sqlite3.connect(path, timeout=10, check_same_thread=check_same_thread)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


V2 = """
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY, created_ts INTEGER NOT NULL, updated_ts INTEGER NOT NULL,
    kind TEXT NOT NULL DEFAULT 'idea',          -- bug | idea | question
    page TEXT, status TEXT NOT NULL DEFAULT 'new', -- new | doing | done | needinfo | wontfix
    title TEXT NOT NULL, seen_ts INTEGER         -- 用户看到过的最后一条 Manager 消息 id
);
CREATE TABLE IF NOT EXISTS ticket_messages (
    id INTEGER PRIMARY KEY, ticket_id INTEGER NOT NULL REFERENCES tickets(id),
    ts INTEGER NOT NULL, author TEXT NOT NULL,   -- user | manager
    body TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ticket_messages_ticket ON ticket_messages(ticket_id, ts);
CREATE TABLE IF NOT EXISTS hunts (
    id INTEGER PRIMARY KEY, created_ts INTEGER NOT NULL, finished_ts INTEGER,
    query TEXT NOT NULL, plan TEXT,              -- AI 结构化后的检索方案 JSON
    status TEXT NOT NULL DEFAULT 'queued',       -- queued | running | ok | failed
    error TEXT, log TEXT, cost_cny REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS hunt_results (
    id INTEGER PRIMARY KEY, hunt_id INTEGER NOT NULL REFERENCES hunts(id),
    video_id TEXT NOT NULL REFERENCES videos(id), rank INTEGER, match INTEGER,
    reason TEXT, matched TEXT, card TEXT, status TEXT NOT NULL DEFAULT 'pending', -- pending | kept | skipped
    UNIQUE(hunt_id, video_id)
);
"""

V3 = """
CREATE TABLE IF NOT EXISTS imports (
    id INTEGER PRIMARY KEY, created_ts INTEGER NOT NULL, finished_ts INTEGER,
    status TEXT NOT NULL DEFAULT 'queued'
);
CREATE TABLE IF NOT EXISTS import_items (
    id INTEGER PRIMARY KEY, import_id INTEGER NOT NULL REFERENCES imports(id),
    url TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
    video_id TEXT, kb_card_id INTEGER REFERENCES kb_cards(id), error TEXT,
    UNIQUE(import_id, url)
);
CREATE INDEX IF NOT EXISTS import_items_batch ON import_items(import_id, id);
"""


def migrate(connection: sqlite3.Connection) -> None:
    schema = Path(__file__).with_name("schema.sql").read_text()
    connection.executescript(schema)
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version < 2:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(kb_cards)")}
        if "card" not in columns:
            connection.execute("ALTER TABLE kb_cards ADD COLUMN card TEXT")
        connection.executescript(V2)
    if version < 3:
        connection.executescript(V3)
        connection.execute("PRAGMA user_version = 3")
    connection.commit()
