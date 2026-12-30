"""SQLite storage layer for medverify.

Provides :class:`Store`, a thin wrapper around a SQLite database opened in
WAL (write-ahead logging) mode.  All write operations run inside
transactions so that state changes (for example run-status transitions) are
atomic.  The schema covers five tables: ``documents``, ``chunks``, ``runs``,
``cache`` and ``verdicts``.

Only the Python standard library is used.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Union

__all__ = ["Store"]

PathLike = Union[str, Path]


def _now_iso() -> str:
    """Return the current UTC time as an ISO-8601 string."""
    return datetime.now(timezone.utc).isoformat()


_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS documents (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source TEXT NOT NULL,
        version TEXT NOT NULL,
        doc_hash TEXT NOT NULL UNIQUE,
        ingested_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS chunks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chunk_id TEXT NOT NULL UNIQUE,
        doc_id INTEGER NOT NULL REFERENCES documents(id),
        seq INTEGER NOT NULL,
        text TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL,
        status TEXT NOT NULL,
        payload_json TEXT,
        result_json TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS cache (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS verdicts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id INTEGER NOT NULL REFERENCES runs(id),
        claim TEXT NOT NULL,
        verdict TEXT NOT NULL,
        evidence_chunk_ids_json TEXT NOT NULL,
        reason TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
)


class Store:
    """SQLite-backed store for documents, chunks, runs, cache and verdicts.

    The underlying connection is opened in WAL mode so readers and writers
    do not block each other.  A lock serialises access from multiple
    threads, and every write is wrapped in a transaction.

    :param db_path: Filesystem path of the SQLite database file.
    """

    def __init__(self, db_path: PathLike) -> None:
        """Open (creating if needed) the database and initialise the schema."""
        self.db_path: Path = Path(db_path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self.init_schema()

    # -- schema ----------------------------------------------------------

    def init_schema(self) -> None:
        """Create all tables if they do not already exist (idempotent)."""
        with self._lock, self._conn:
            for statement in _SCHEMA_STATEMENTS:
                self._conn.execute(statement)

    # -- documents -------------------------------------------------------

    def add_document(self, source: str, version: str, doc_hash: str) -> int:
        """Insert a document and return its ``doc_id``.

        Deduplication is by ``doc_hash``: if a document with the same hash
        already exists, its existing id is returned and no new row is made.
        """
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO documents (source, version, doc_hash, ingested_at) VALUES (?, ?, ?, ?)",
                (source, version, doc_hash, _now_iso()),
            )
            row = self._conn.execute(
                "SELECT id FROM documents WHERE doc_hash = ?", (doc_hash,)
            ).fetchone()
        return int(row["id"])

    def get_document_by_hash(self, doc_hash: str) -> dict[str, Any] | None:
        """Return the document row for ``doc_hash``, or ``None`` if absent."""
        row = self._conn.execute(
            "SELECT id, source, version, doc_hash, ingested_at FROM documents WHERE doc_hash = ?",
            (doc_hash,),
        ).fetchone()
        return dict(row) if row is not None else None

    # -- chunks ----------------------------------------------------------

    def add_chunks(self, doc_id: int, chunks: list[dict[str, Any]]) -> None:
        """Insert chunks for ``doc_id`` in one transaction.

        Each item must contain ``chunk_id`` (str), ``text`` (str) and
        ``seq`` (int).  Chunks whose ``chunk_id`` already exists are skipped.
        """
        if not chunks:
            return
        with self._lock, self._conn:
            self._conn.executemany(
                "INSERT OR IGNORE INTO chunks (chunk_id, doc_id, seq, text) VALUES (?, ?, ?, ?)",
                [(c["chunk_id"], doc_id, int(c["seq"]), c["text"]) for c in chunks],
            )

    def get_chunks(self) -> list[dict[str, Any]]:
        """Return all chunks joined with their document metadata.

        Each item contains ``chunk_id``, ``doc_id``, ``text``, ``source``,
        ``version`` and ``seq``, ordered by ``doc_id`` then ``seq``.
        """
        rows = self._conn.execute(
            "SELECT c.chunk_id, c.doc_id, c.seq, c.text, d.source, d.version "
            "FROM chunks c JOIN documents d ON d.id = c.doc_id "
            "ORDER BY c.doc_id, c.seq",
        ).fetchall()
        return [dict(row) for row in rows]

    # -- runs ------------------------------------------------------------

    def record_run(self, kind: str, payload: dict[str, Any]) -> int:
        """Record a new run with status ``running`` and return its id."""
        now = _now_iso()
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "INSERT INTO runs (kind, status, payload_json, result_json, created_at, updated_at) VALUES (?, 'running', ?, NULL, ?, ?)",
                (kind, json.dumps(payload, ensure_ascii=False), now, now),
            )
            return int(cursor.lastrowid)

    def update_run_status(
        self, run_id: int, status: str, result: dict[str, Any] | None = None
    ) -> None:
        """Atomically update a run's status (and result, when given).

        When ``result`` is ``None`` the previously stored result is kept;
        when a dict is supplied it replaces the stored result.
        """
        with self._lock, self._conn:
            if result is None:
                self._conn.execute(
                    "UPDATE runs SET status = ?, updated_at = ? WHERE id = ?",
                    (status, _now_iso(), run_id),
                )
            else:
                self._conn.execute(
                    "UPDATE runs SET status = ?, result_json = ?, updated_at = ? WHERE id = ?",
                    (status, json.dumps(result, ensure_ascii=False), _now_iso(), run_id),
                )

    def get_runs(self, status: str | None = None) -> list[dict[str, Any]]:
        """Return runs ordered by id, optionally filtered by ``status``.

        Each item contains ``id``, ``kind``, ``status``, ``payload``,
        ``result`` and ``created_at`` (payload/result are decoded JSON).
        """
        if status is None:
            rows = self._conn.execute(
                "SELECT id, kind, status, payload_json, result_json, created_at FROM runs ORDER BY id",
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT id, kind, status, payload_json, result_json, created_at FROM runs WHERE status = ? ORDER BY id",
                (status,),
            ).fetchall()
        runs: list[dict[str, Any]] = []
        for row in rows:
            runs.append(
                {
                    "id": row["id"],
                    "kind": row["kind"],
                    "status": row["status"],
                    "payload": json.loads(row["payload_json"]) if row["payload_json"] else None,
                    "result": json.loads(row["result_json"]) if row["result_json"] else None,
                    "created_at": row["created_at"],
                }
            )
        return runs

    # -- cache -----------------------------------------------------------

    def cache_get(self, key: str) -> str | None:
        """Return the cached value for ``key``, or ``None`` on a miss."""
        row = self._conn.execute(
            "SELECT value FROM cache WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row is not None else None

    def cache_put(self, key: str, value: str) -> None:
        """Store ``value`` under ``key``, overwriting any previous entry."""
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO cache (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (key, value, _now_iso()),
            )

    # -- verdicts --------------------------------------------------------

    def insert_verdicts(self, run_id: int, verdicts: list[dict[str, Any]]) -> None:
        """Insert verdict rows for ``run_id`` in one transaction.

        Each item must contain ``claim``, ``verdict`` and ``reason``;
        ``evidence_chunk_ids`` (a list of chunk ids) is optional.
        """
        if not verdicts:
            return
        now = _now_iso()
        with self._lock, self._conn:
            self._conn.executemany(
                "INSERT INTO verdicts (run_id, claim, verdict, evidence_chunk_ids_json, reason, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (
                        run_id,
                        v["claim"],
                        v["verdict"],
                        json.dumps(v.get("evidence_chunk_ids", []), ensure_ascii=False),
                        v.get("reason", ""),
                        now,
                    )
                    for v in verdicts
                ],
            )

    # -- lifecycle -------------------------------------------------------

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        with self._lock:
            self._conn.close()

    def __enter__(self) -> "Store":
        """Return the store for use in a ``with`` block."""
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        """Close the store when leaving a ``with`` block."""
        self.close()
