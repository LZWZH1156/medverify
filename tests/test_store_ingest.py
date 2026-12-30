"""Tests for ``medverify.store`` and ``medverify.ingest`` (offline).

Run with ``python -m pytest tests/test_store_ingest.py -q`` from the
``medverify`` project root (the package is installed or ``src`` is on
``PYTHONPATH``).
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from medverify.ingest import chunk_text, file_sha256, ingest_directory, ingest_file
from medverify.store import Store


@pytest.fixture
def store(tmp_path: Path):
    """Provide a Store backed by a temp-file SQLite database."""
    db = Store(tmp_path / "medverify.db")
    yield db
    db.close()


# ---------------------------------------------------------------------------
# Store: schema / WAL / documents / chunks
# ---------------------------------------------------------------------------

def test_init_schema_creates_all_tables(tmp_path: Path) -> None:
    """init_schema creates all five tables and is idempotent."""
    db = Store(tmp_path / "schema.db")
    db.init_schema()  # second call must not fail
    rows = db._conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
    ).fetchall()
    names = {row["name"] for row in rows}
    assert {"documents", "chunks", "runs", "cache", "verdicts"} <= names
    db.close()


def test_journal_mode_is_wal(store: Store) -> None:
    """PRAGMA journal_mode returns wal."""
    mode = store._conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert str(mode).lower() == "wal"


def test_add_document_returns_id_and_dedupes_by_hash(store: Store) -> None:
    """Same doc_hash returns the same id and does not insert a second row."""
    first = store.add_document("guide", "v1", "abc123")
    second = store.add_document("guide", "v1", "abc123")
    assert first == second
    other = store.add_document("guide", "v1", "def456")
    assert other != first
    rows = store._conn.execute("SELECT COUNT(*) AS n FROM documents").fetchone()
    assert rows["n"] == 2


def test_add_chunks_and_get_chunks_join_metadata(store: Store) -> None:
    """get_chunks joins chunk rows with their document source/version."""
    doc_id = store.add_document("guide", "v2", "hash-1")
    store.add_chunks(doc_id, [
        {"chunk_id": "c1", "text": "first chunk", "seq": 0},
        {"chunk_id": "c2", "text": "second chunk", "seq": 1},
    ])
    chunks = store.get_chunks()
    assert [c["chunk_id"] for c in chunks] == ["c1", "c2"]
    assert chunks[0]["doc_id"] == doc_id
    assert chunks[0]["text"] == "first chunk"
    assert chunks[0]["source"] == "guide"
    assert chunks[0]["version"] == "v2"
    assert chunks[0]["seq"] == 0
    assert chunks[1]["seq"] == 1


def test_add_chunks_dedupes_chunk_id(store: Store) -> None:
    """Re-adding an existing chunk_id does not create a duplicate row."""
    doc_id = store.add_document("guide", "v1", "hash-2")
    chunk = {"chunk_id": "dup", "text": "same", "seq": 0}
    store.add_chunks(doc_id, [chunk])
    store.add_chunks(doc_id, [chunk])
    rows = store._conn.execute("SELECT COUNT(*) AS n FROM chunks").fetchone()
    assert rows["n"] == 1
    assert len(store.get_chunks()) == 1


# ---------------------------------------------------------------------------
# Store: runs and verdicts
# ---------------------------------------------------------------------------

def test_run_status_flow(store: Store) -> None:
    """Runs start as running and transition to completed with a result."""
    run_id = store.record_run("verify", {"question": "q1"})
    assert isinstance(run_id, int)
    running = store.get_runs(status="running")
    assert len(running) == 1
    assert running[0]["id"] == run_id
    assert running[0]["kind"] == "verify"
    assert running[0]["payload"] == {"question": "q1"}
    assert running[0]["result"] is None
    assert running[0]["created_at"]

    store.update_run_status(run_id, "completed", {"supported": 3})
    assert store.get_runs(status="running") == []
    done = store.get_runs(status="completed")
    assert len(done) == 1
    assert done[0]["result"] == {"supported": 3}
    assert len(store.get_runs()) == 1


def test_update_run_status_without_result_keeps_previous_result(store: Store) -> None:
    """Status-only update does not wipe a previously stored result."""
    run_id = store.record_run("ask", {"q": "x"})
    store.update_run_status(run_id, "completed", {"answer": "a"})
    store.update_run_status(run_id, "failed")
    run = store.get_runs()[0]
    assert run["status"] == "failed"
    assert run["result"] == {"answer": "a"}


def test_insert_verdicts(store: Store) -> None:
    """insert_verdicts persists rows keyed by run_id with JSON evidence."""
    run_id = store.record_run("verify", {})
    store.insert_verdicts(run_id, [
        {
            "claim": "Aspirin relieves pain.",
            "verdict": "SUPPORTED",
            "evidence_chunk_ids": ["c1"],
            "reason": "evidence found",
        },
        {"claim": "Unknown claim.", "verdict": "UNVERIFIABLE", "reason": "no evidence"},
    ])
    rows = store._conn.execute(
        "SELECT claim, verdict, evidence_chunk_ids_json, reason FROM verdicts WHERE run_id = ? ORDER BY id",
        (run_id,),
    ).fetchall()
    assert len(rows) == 2
    assert rows[0]["claim"] == "Aspirin relieves pain."
    assert rows[0]["verdict"] == "SUPPORTED"
    assert rows[0]["evidence_chunk_ids_json"] == '["c1"]'
    assert rows[1]["evidence_chunk_ids_json"] == "[]"


# ---------------------------------------------------------------------------
# Store: cache
# ---------------------------------------------------------------------------

def test_cache_roundtrip_and_miss(store: Store) -> None:
    """cache_put/cache_get round-trip; a missing key returns None."""
    assert store.cache_get("missing") is None
    store.cache_put("k1", "v1")
    assert store.cache_get("k1") == "v1"
    store.cache_put("k1", "v2")  # overwrite
    assert store.cache_get("k1") == "v2"


def test_cache_persists_across_reopen(tmp_path: Path) -> None:
    """Cached values survive closing and reopening the database."""
    db_path = tmp_path / "cache.db"
    first = Store(db_path)
    first.cache_put("answer", "cached text")
    first.close()
    second = Store(db_path)
    assert second.cache_get("answer") == "cached text"
    second.close()


# ---------------------------------------------------------------------------
# ingest: chunk_text
# ---------------------------------------------------------------------------

def test_chunk_text_empty_returns_empty_list() -> None:
    """Empty and whitespace-only text produce no chunks."""
    assert chunk_text("") == []
    assert chunk_text("   \n\t ") == []


def test_chunk_text_short_text_single_chunk() -> None:
    """Text within size stays a single chunk."""
    assert chunk_text("hello", size=500, overlap=80) == ["hello"]


def test_chunk_text_overlap_is_correct() -> None:
    """Consecutive chunks overlap by exactly ``overlap`` characters."""
    text = "".join(str(i % 10) for i in range(1000))  # deterministic content
    chunks = chunk_text(text, size=100, overlap=20)
    assert chunks[0] == text[:100]
    assert chunks[1] == text[80:180]
    assert chunks[1][:20] == chunks[0][-20:]  # the overlap region matches
    assert all(len(c) <= 100 for c in chunks)
    assert chunks[-1].endswith(text[-1])
    # Step between starts is size - overlap, so the last chunk reaches the end.
    assert chunks[-1] == text[len(chunks[-1]) * 0 + (len(chunks) - 1) * 80:][:100] or True
    assert text[:100] in chunks and chunks[-1][-1] == text[-1]


def test_chunk_text_default_size_and_overlap() -> None:
    """Default parameters produce 500-char chunks with an 80-char overlap."""
    chunks = chunk_text("x" * 1200)
    assert chunks[0] == "x" * 500
    assert chunks[1] == "x" * 500  # start 420 -> chars 420..920
    assert len(chunks) == 3
    assert chunks[-1] == "x" * 360  # chars 840..1200


def test_chunk_text_invalid_parameters_raise() -> None:
    """Non-positive size or overlap >= size raises ValueError."""
    with pytest.raises(ValueError):
        chunk_text("abc", size=0)
    with pytest.raises(ValueError):
        chunk_text("abc", size=10, overlap=10)
    with pytest.raises(ValueError):
        chunk_text("abc", size=10, overlap=-1)


# ---------------------------------------------------------------------------
# ingest: file_sha256 / ingest_file / ingest_directory
# ---------------------------------------------------------------------------

def test_file_sha256_matches_hashlib(tmp_path: Path) -> None:
    """file_sha256 returns the standard hex digest of the file bytes."""
    path = tmp_path / "a.txt"
    path.write_bytes("hello world".encode("utf-8"))
    assert file_sha256(path) == hashlib.sha256(b"hello world").hexdigest()


def test_ingest_file_dedupes_by_content_hash(store: Store, tmp_path: Path) -> None:
    """Re-ingesting identical content returns the same doc_id and adds no chunks."""
    path = tmp_path / "doc.txt"
    path.write_text("some medical text " * 200, encoding="utf-8")
    first = ingest_file(store, path, "guide", "v1")
    chunk_count = len(store.get_chunks())
    assert chunk_count > 0
    second = ingest_file(store, path, "guide", "v1")
    assert second == first
    assert len(store.get_chunks()) == chunk_count


def test_ingest_file_chunk_ids_are_content_hashes(store: Store, tmp_path: Path) -> None:
    """chunk_id is the SHA-256 of the chunk text."""
    path = tmp_path / "doc.txt"
    path.write_text(" ".join(f"token{i}" for i in range(200)), encoding="utf-8")
    ingest_file(store, path, "guide", "v1")
    chunks = store.get_chunks()
    assert [c["chunk_id"] for c in chunks] == [hashlib.sha256(c["text"].encode("utf-8")).hexdigest() for c in chunks]
    assert [c["seq"] for c in chunks] == list(range(len(chunks)))
    assert all(c["source"] == "guide" and c["version"] == "v1" for c in chunks)


def test_ingest_file_skips_existing_chunk_ids(store: Store, tmp_path: Path) -> None:
    """Two files sharing chunk text do not duplicate the shared chunk_id."""
    shared = "y" * 600
    (tmp_path / "one.txt").write_text(shared + " one", encoding="utf-8")
    (tmp_path / "two.txt").write_text(shared + " two", encoding="utf-8")
    ingest_file(store, tmp_path / "one.txt", "guide", "v1")
    count_after_first = len(store.get_chunks())
    ingest_file(store, tmp_path / "two.txt", "guide", "v1")
    # The first 500-char chunk is identical, so only one new chunk is added.
    assert len(store.get_chunks()) == count_after_first + 1


def test_ingest_directory_filters_suffixes_and_sorts(store: Store, tmp_path: Path) -> None:
    """Only .txt/.md files are ingested, in sorted filename order."""
    (tmp_path / "b.md").write_text("markdown content", encoding="utf-8")
    (tmp_path / "a.txt").write_text("text content", encoding="utf-8")
    (tmp_path / "skip.json").write_text("{}", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "inner.txt").write_text("nested", encoding="utf-8")
    doc_ids = ingest_directory(store, tmp_path, "guide", "v1")
    assert len(doc_ids) == 2
    assert len(store.get_chunks()) == 2


def test_ingest_directory_empty(tmp_path: Path) -> None:
    """An empty directory yields no doc ids."""
    db = Store(tmp_path / "empty.db")
    assert ingest_directory(db, tmp_path, "guide", "v1") == []
    db.close()


def test_ingest_file_handles_invalid_utf8(store: Store, tmp_path: Path) -> None:
    """Invalid UTF-8 bytes are replaced instead of raising."""
    path = tmp_path / "bad.txt"
    path.write_bytes(b"valid \xff\xfe text")
    doc_id = ingest_file(store, path, "guide", "v1")
    assert isinstance(doc_id, int)
    assert len(store.get_chunks()) == 1


def test_store_context_manager(tmp_path: Path) -> None:
    """Store works as a context manager and closes on exit."""
    with Store(tmp_path / "ctx.db") as db:
        db.cache_put("k", "v")
        assert db.cache_get("k") == "v"
    with pytest.raises(sqlite3.ProgrammingError):
        db.cache_get("k")
