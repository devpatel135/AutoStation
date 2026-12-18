"""Durable local design sessions; context snapshots survive application restart."""
from __future__ import annotations

import contextlib
import json
import os
import sqlite3
from pathlib import Path

from .chain import DesignSession
from .context import StudioContext


class SessionStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    @contextlib.contextmanager
    def _db(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=30)
        db.execute("CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, data TEXT NOT NULL)")
        self.path.chmod(0o600)
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def __setitem__(self, key, session):
        data = {"goal": session.goal, "steps": session.steps, "clarifications": session.clarifications,
                "context": session.ctx.text, "sources": session.ctx.sources}
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO sessions VALUES(?,?)", (key, json.dumps(data)))

    def get(self, key, default=None):
        with self._db() as db:
            row = db.execute("SELECT data FROM sessions WHERE id=?", (key,)).fetchone()
        if row is None:
            return default
        data = json.loads(row[0])
        if not data["context"] and 'restored-checkpoint-context-requires-refresh' in data["sources"]:
            from .context import build_studio_context
            context = build_studio_context()
            session = DesignSession(key, data["goal"], context, data["steps"], data["clarifications"])
            self[key] = session
            return session
        return DesignSession(key, data["goal"], StudioContext(data["context"], data["sources"]),
                             data["steps"], data["clarifications"])

    def pop(self, key, default=None):
        with self._db() as db:
            db.execute("DELETE FROM sessions WHERE id=?", (key,))
        return default
