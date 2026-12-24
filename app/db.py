import sqlite3
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE,
    name          TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    level         INTEGER NOT NULL CHECK (level BETWEEN 1 AND 3)
);
CREATE TABLE IF NOT EXISTS chunks (
    -- 지운 번호를 다시 쓰지 않는다. 지난 답변이 다른 청크를 가리키면 안 된다.
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    document  TEXT NOT NULL,
    section   TEXT NOT NULL,
    content   TEXT NOT NULL,
    min_level INTEGER NOT NULL CHECK (min_level BETWEEN 1 AND 3),
    embedding BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS chats (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    title   TEXT NOT NULL
);
-- 청크 원문은 복사하지 않고 ID만 남긴다. 다시 볼 때 이 ID로 권한을 검사한다.
CREATE TABLE IF NOT EXISTS messages (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id      INTEGER NOT NULL REFERENCES chats(id),
    question     TEXT NOT NULL,
    answer       TEXT,
    answer_error TEXT,
    chunk_ids    TEXT NOT NULL
);
"""


@contextmanager
def connect(path):
    """성공하면 커밋, 예외면 롤백하고 항상 닫는다."""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_schema(conn):
    conn.executescript(SCHEMA)
