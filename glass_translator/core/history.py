from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Iterator
from datetime import datetime
from typing import Any
from uuid import uuid4

from glass_translator.config import HISTORY_DB_PATH, ensure_app_dir


class HistoryManager:
    """Bounded in-memory history with indexed, paged SQLite persistence."""

    MEMORY_LIMIT = 300
    DEFAULT_PAGE_SIZE = 30

    def __init__(self, persistent: bool = False) -> None:
        self.items: list[dict[str, Any]] = []
        self.persistent = bool(persistent)
        ensure_app_dir()
        if self.persistent:
            self._init_db()
            self._load_db()

    def _connect(self) -> sqlite3.Connection:
        ensure_app_dir()
        connection = sqlite3.connect(HISTORY_DB_PATH, timeout=2.0)
        connection.execute("PRAGMA busy_timeout=2000")
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """Use a transaction and always close SQLite handles after each operation.

        sqlite3.Connection.__exit__ commits/rolls back but does not close the
        connection. A dedicated wrapper prevents handles accumulating during
        repeated history inserts, searches and favorites updates.
        """
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _init_db(self) -> None:
        with self._connection() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS history (
                    id TEXT PRIMARY KEY,
                    timestamp TEXT NOT NULL,
                    original TEXT NOT NULL,
                    translated TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    favorite INTEGER NOT NULL DEFAULT 0
                )"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_history_timestamp ON history(timestamp DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_history_favorite_timestamp ON history(favorite, timestamp DESC)"
            )
            connection.execute("PRAGMA journal_mode=WAL")
            connection.commit()

    @staticmethod
    def _row_to_item(row: tuple[Any, ...]) -> dict[str, Any]:
        return {
            "id": row[0],
            "timestamp": row[1],
            "original": row[2],
            "translated": row[3],
            "mode": row[4],
            "favorite": bool(row[5]),
        }

    def _load_db(self) -> None:
        """Load only a small recent window; the history dialog pages the full DB."""
        try:
            with self._connection() as connection:
                rows = connection.execute(
                    "SELECT id, timestamp, original, translated, mode, favorite "
                    "FROM history ORDER BY timestamp DESC LIMIT ?",
                    (self.MEMORY_LIMIT,),
                ).fetchall()
            self.items = [self._row_to_item(row) for row in rows]
        except sqlite3.Error:
            self.items = []

    def add(self, original: str, translated: str, mode: str) -> dict[str, Any]:
        item = {
            "id": str(uuid4()),
            "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
            "original": str(original),
            "translated": str(translated),
            "mode": str(mode),
            "favorite": False,
        }
        self.items.insert(0, item)
        del self.items[self.MEMORY_LIMIT:]
        if self.persistent:
            self._persist_item(item)
        return item

    def _persist_item(self, item: dict[str, Any]) -> None:
        try:
            with self._connection() as connection:
                connection.execute(
                    "INSERT OR REPLACE INTO history "
                    "(id, timestamp, original, translated, mode, favorite) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        item["id"], item["timestamp"], item["original"], item["translated"],
                        item["mode"], int(item["favorite"]),
                    ),
                )
        except sqlite3.Error:
            # History is optional; a database failure must never block translation.
            pass

    @staticmethod
    def _like_pattern(query: str) -> str:
        escaped = str(query).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return f"%{escaped}%"

    def search_page(
        self, query: str = "", offset: int = 0, limit: int = DEFAULT_PAGE_SIZE,
        favorites_only: bool = False,
    ) -> list[dict[str, Any]]:
        offset = max(0, int(offset))
        limit = max(1, min(100, int(limit)))
        query = str(query or "").strip()
        if self.persistent:
            clauses: list[str] = []
            params: list[Any] = []
            if query:
                pattern = self._like_pattern(query)
                clauses.append("(original LIKE ? ESCAPE '\\' OR translated LIKE ? ESCAPE '\\')")
                params.extend((pattern, pattern))
            if favorites_only:
                clauses.append("favorite = 1")
            where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
            try:
                with self._connection() as connection:
                    rows = connection.execute(
                        "SELECT id, timestamp, original, translated, mode, favorite FROM history"
                        f"{where} ORDER BY timestamp DESC LIMIT ? OFFSET ?",
                        (*params, limit, offset),
                    ).fetchall()
                return [self._row_to_item(row) for row in rows]
            except sqlite3.Error:
                return []

        matched = self.items
        if query:
            folded = query.casefold()
            matched = [
                item for item in matched
                if folded in item["original"].casefold() or folded in item["translated"].casefold()
            ]
        if favorites_only:
            matched = [item for item in matched if item.get("favorite")]
        return [dict(item) for item in matched[offset:offset + limit]]

    def count(self, query: str = "", favorites_only: bool = False) -> int:
        query = str(query or "").strip()
        if self.persistent:
            clauses: list[str] = []
            params: list[Any] = []
            if query:
                pattern = self._like_pattern(query)
                clauses.append("(original LIKE ? ESCAPE '\\' OR translated LIKE ? ESCAPE '\\')")
                params.extend((pattern, pattern))
            if favorites_only:
                clauses.append("favorite = 1")
            where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
            try:
                with self._connection() as connection:
                    row = connection.execute(f"SELECT COUNT(*) FROM history{where}", params).fetchone()
                return int(row[0] if row else 0)
            except sqlite3.Error:
                return 0
        folded = query.casefold()
        return sum(
            1 for item in self.items
            if (not folded or folded in item["original"].casefold() or folded in item["translated"].casefold())
            and (not favorites_only or item.get("favorite"))
        )

    def all_items(self) -> list[dict[str, Any]]:
        """Return all records only for explicit export actions."""
        if self.persistent:
            try:
                with self._connection() as connection:
                    rows = connection.execute(
                        "SELECT id, timestamp, original, translated, mode, favorite "
                        "FROM history ORDER BY timestamp DESC"
                    ).fetchall()
                return [self._row_to_item(row) for row in rows]
            except sqlite3.Error:
                return []
        return [dict(item) for item in self.items]

    def set_favorite(self, item_id: str, favorite: bool) -> None:
        for item in self.items:
            if item["id"] == item_id:
                item["favorite"] = bool(favorite)
                break
        if self.persistent:
            try:
                with self._connection() as connection:
                    connection.execute(
                        "UPDATE history SET favorite = ? WHERE id = ?", (int(favorite), item_id)
                    )
            except sqlite3.Error:
                pass

    def clear(self) -> None:
        self.items.clear()
        if self.persistent:
            try:
                with self._connection() as connection:
                    connection.execute("DELETE FROM history")
            except sqlite3.Error:
                pass

    def set_persistent(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self.persistent:
            return
        if enabled:
            self.persistent = True
            self._init_db()
            try:
                with self._connection() as connection:
                    connection.executemany(
                        "INSERT OR REPLACE INTO history "
                        "(id, timestamp, original, translated, mode, favorite) VALUES (?, ?, ?, ?, ?, ?)",
                        [
                            (
                                item["id"], item["timestamp"], item["original"], item["translated"],
                                item["mode"], int(item["favorite"]),
                            )
                            for item in self.items
                        ],
                    )
            except sqlite3.Error:
                pass
            return

        self.persistent = False
        # Persistent history is explicitly opt-in; disabling removes the database and WAL files.
        for candidate in (HISTORY_DB_PATH, HISTORY_DB_PATH.with_name(HISTORY_DB_PATH.name + "-wal"),
                          HISTORY_DB_PATH.with_name(HISTORY_DB_PATH.name + "-shm")):
            try:
                if candidate.exists():
                    candidate.unlink()
            except OSError:
                try:
                    with self._connection() as connection:
                        connection.execute("DELETE FROM history")
                except sqlite3.Error:
                    pass
