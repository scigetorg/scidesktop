"""The part of diskcache's interface terndata.ecoplots uses. Values are stored as
JSON in SQLite, so reading a cache file another user wrote cannot run code.
Added by scidesktop (patch_ecoplots.py)."""
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path


class Cache:
    def __init__(self, directory):
        Path(directory).mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(
            Path(directory) / "scidesktop-labels.sqlite3", timeout=60, isolation_level=None
        )
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS labels (key TEXT PRIMARY KEY, value TEXT NOT NULL, expires REAL)"
        )

    def get(self, key, default=None):
        row = self._db.execute(
            "SELECT value FROM labels WHERE key = ? AND (expires IS NULL OR expires > ?)",
            (key, time.time()),
        ).fetchone()
        return default if row is None else json.loads(row[0])

    def set(self, key, value, expire=None):
        self._db.execute(
            "INSERT OR REPLACE INTO labels VALUES (?, ?, ?)",
            (key, json.dumps(value), None if expire is None else time.time() + expire),
        )

    @contextmanager
    def transact(self):
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        self._db.execute("COMMIT")

    def close(self):
        self._db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
