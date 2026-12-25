"""Requests, their status and their events, in SQLite."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    message TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    summary TEXT,
    reason TEXT,
    branch TEXT,
    base_commit TEXT,
    commit_id TEXT,
    diff TEXT,
    cost_usd REAL,
    page TEXT,
    expected_text TEXT,
    attempts INTEGER,
    test_output TEXT,
    tested_commit TEXT,
    client_reply TEXT
);
CREATE TABLE IF NOT EXISTS approvals (
    request_id TEXT NOT NULL REFERENCES requests(id),
    commit_id TEXT NOT NULL,
    at TEXT NOT NULL,
    PRIMARY KEY (request_id, commit_id)
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    request_id TEXT NOT NULL REFERENCES requests(id),
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    detail TEXT NOT NULL
);
"""
# Columns added after the first version, for databases created before them.
ADDED_COLUMNS = {
    "page": "TEXT",
    "expected_text": "TEXT",
    "attempts": "INTEGER",
    "test_output": "TEXT",
    "tested_commit": "TEXT",
    "client_reply": "TEXT",
}
UPDATABLE = {
    "status", "summary", "reason", "branch", "base_commit", "commit_id", "diff", "cost_usd",
    *ADDED_COLUMNS,
}


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.executescript(SCHEMA)
            existing = {row["name"] for row in db.execute("PRAGMA table_info(requests)")}
            for name, column_type in ADDED_COLUMNS.items():
                if name not in existing:
                    db.execute(f"ALTER TABLE requests ADD COLUMN {name} {column_type}")

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def create(self, request_id: str, message: str, mode: str) -> None:
        with closing(self._connect()) as db, db:
            db.execute(
                "INSERT INTO requests (id, created_at, message, mode, status)"
                " VALUES (?, ?, ?, ?, 'received')",
                (request_id, now(), message, mode),
            )
        self.event(request_id, "received", message)

    def update(self, request_id: str, **values) -> None:
        if not values.keys() <= UPDATABLE:
            raise ValueError(f"Unknown fields: {values.keys() - UPDATABLE}")
        columns = ", ".join(f"{name} = ?" for name in values)
        with closing(self._connect()) as db, db:
            db.execute(
                f"UPDATE requests SET {columns} WHERE id = ?", (*values.values(), request_id)
            )

    def add_cost(self, request_id: str, cost_usd: float | None) -> None:
        if cost_usd is not None:
            with closing(self._connect()) as db, db:
                db.execute(
                    "UPDATE requests SET cost_usd = COALESCE(cost_usd, 0) + ? WHERE id = ?",
                    (cost_usd, request_id),
                )

    def event(self, request_id: str, kind: str, detail: str = "") -> None:
        with closing(self._connect()) as db, db:
            db.execute(
                "INSERT INTO events (request_id, at, kind, detail) VALUES (?, ?, ?, ?)",
                (request_id, now(), kind, detail),
            )

    def get(self, request_id: str) -> dict | None:
        with closing(self._connect()) as db:
            row = db.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
            return dict(row) if row else None

    def all(self) -> list[dict]:
        """All requests, newest first."""
        with closing(self._connect()) as db:
            rows = db.execute("SELECT * FROM requests ORDER BY created_at DESC, rowid DESC")
            return [dict(row) for row in rows]

    def decide(self, request_id: str, commit_id: str, new_status: str, approve: bool) -> bool:
        """Record a person's decision on a waiting request.

        Returns False if the request is no longer waiting, or if the decision was made about a
        different commit. Doing it in one step means two clicks can't both count.
        """
        with closing(self._connect()) as db, db:
            changed = db.execute(
                "UPDATE requests SET status = ?"
                " WHERE id = ? AND status = 'awaiting_approval' AND tested_commit = ?",
                (new_status, request_id, commit_id),
            ).rowcount
            if changed and approve:
                db.execute(
                    "INSERT INTO approvals (request_id, commit_id, at) VALUES (?, ?, ?)",
                    (request_id, commit_id, now()),
                )
            return bool(changed)

    def is_approved(self, request_id: str, commit_id: str) -> bool:
        with closing(self._connect()) as db:
            return db.execute(
                "SELECT 1 FROM approvals WHERE request_id = ? AND commit_id = ?",
                (request_id, commit_id),
            ).fetchone() is not None

    def events(self, request_id: str) -> list[dict]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT at, kind, detail FROM events WHERE request_id = ? ORDER BY id", (request_id,)
            )
            return [dict(row) for row in rows]
