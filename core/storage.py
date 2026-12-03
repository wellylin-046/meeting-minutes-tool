"""SQLite 儲存：會議資料與錄音紀錄（事件）。"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS meetings (
    id           TEXT PRIMARY KEY,
    title        TEXT NOT NULL,
    status       TEXT NOT NULL,          -- recording | paused | processing | done | failed
    created_at   TEXT NOT NULL,
    ended_at     TEXT,
    duration_sec REAL,
    audio_path   TEXT,
    transcript   TEXT,                   -- JSON：[{start, end, text}]
    minutes      TEXT,                   -- JSON：{summary, decisions, action_items}
    steps        TEXT NOT NULL DEFAULT '{}',  -- JSON：{transcribe: done, ...}
    error        TEXT,
    warning      TEXT                    -- 不影響處理的提醒，例如錄音幾乎沒聲音
);
CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    ts         TEXT NOT NULL,
    type       TEXT NOT NULL,            -- start | pause | resume | stop | step_* | error | recovered
    detail     TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_meeting ON events(meeting_id);
"""

JSON_FIELDS = ("transcript", "minutes", "steps")
UPDATABLE = {"title", "status", "ended_at", "duration_sec", "audio_path",
             "transcript", "minutes", "steps", "error", "warning"}


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Storage:
    def __init__(self, db_path: Path):
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.executescript(SCHEMA)
        self._migrate()

    def _migrate(self) -> None:
        """舊版資料庫補上新欄位。"""
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(meetings)")}
        if "warning" not in cols:
            with self._conn:
                self._conn.execute("ALTER TABLE meetings ADD COLUMN warning TEXT")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _decode(self, row: sqlite3.Row | None) -> dict | None:
        if row is None:
            return None
        d = dict(row)
        for f in JSON_FIELDS:
            if f in d and d[f] is not None:
                d[f] = json.loads(d[f])
        return d

    def create_meeting(self, meeting_id: str, title: str) -> dict:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO meetings (id, title, status, created_at) VALUES (?, ?, 'recording', ?)",
                (meeting_id, title, now_iso()))
        return self.get_meeting(meeting_id)

    def exists(self, meeting_id: str) -> bool:
        with self._lock:
            return self._conn.execute("SELECT 1 FROM meetings WHERE id = ?", (meeting_id,)).fetchone() is not None

    def update_meeting(self, meeting_id: str, **fields: Any) -> None:
        bad = set(fields) - UPDATABLE
        if bad:
            raise ValueError(f"不能更新欄位：{bad}")
        values = [json.dumps(v, ensure_ascii=False) if k in JSON_FIELDS and v is not None else v
                  for k, v in fields.items()]
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self._lock, self._conn:
            self._conn.execute(f"UPDATE meetings SET {cols} WHERE id = ?", (*values, meeting_id))

    def get_meeting(self, meeting_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM meetings WHERE id = ?", (meeting_id,)).fetchone()
        return self._decode(row)

    def list_meetings(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, title, status, created_at, ended_at, duration_sec, steps, error, warning "
                "FROM meetings ORDER BY created_at DESC, id DESC").fetchall()
        return [self._decode(r) for r in rows]

    def search_meetings(self, query: str) -> list[dict]:
        """依標題或逐字稿搜尋會議；空字串等同列出全部會議。"""
        query = query.strip()
        with self._lock:
            if query:
                pattern = f"%{query}%"
                rows = self._conn.execute(
                    "SELECT id, title, status, created_at, ended_at, duration_sec, steps, error, warning "
                    "FROM meetings WHERE title LIKE ? COLLATE NOCASE OR transcript LIKE ? COLLATE NOCASE "
                    "ORDER BY created_at DESC, id DESC", (pattern, pattern)).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT id, title, status, created_at, ended_at, duration_sec, steps, error, warning "
                    "FROM meetings ORDER BY created_at DESC, id DESC").fetchall()
        return [self._decode(r) for r in rows]

    def find_by_status(self, *statuses: str) -> list[dict]:
        marks = ", ".join("?" for _ in statuses)
        with self._lock:
            rows = self._conn.execute(f"SELECT * FROM meetings WHERE status IN ({marks})", statuses).fetchall()
        return [self._decode(r) for r in rows]

    def delete_meeting(self, meeting_id: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM meetings WHERE id = ?", (meeting_id,))

    def add_event(self, meeting_id: str, type_: str, detail: str | None = None) -> None:
        with self._lock, self._conn:
            self._conn.execute("INSERT INTO events (meeting_id, ts, type, detail) VALUES (?, ?, ?, ?)",
                               (meeting_id, now_iso(), type_, detail))

    def list_events(self, meeting_id: str) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT ts, type, detail FROM events WHERE meeting_id = ? ORDER BY id", (meeting_id,)).fetchall()
        return [dict(r) for r in rows]
