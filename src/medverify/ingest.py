"""Document ingestion for medverify.

Reads text files, hashes them for de-duplication, splits them into
overlapping character chunks and stores the chunks through a
:class:`~medverify.store.Store`.  Only the Python standard library is used.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import TYPE_CHECKING, Union

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .store import Store

__all__ = ["chunk_text", "file_sha256", "ingest_file", "ingest_directory"]

PathLike = Union[str, Path]


def chunk_text(text: str, size: int = 500, overlap: int = 80) -> list[str]:
    """Split ``text`` into character chunks of at most ``size`` characters.

    Consecutive chunks overlap by ``overlap`` characters, so the step between
    chunk starts is ``size - overlap``.  Empty or whitespace-only text
    returns an empty list.  Raises :class:`ValueError` when ``size`` is not
    positive or ``overlap`` is not in ``[0, size)``.
    """
    if not text or not text.strip():
        return []
    if size <= 0:
        raise ValueError(f"size must be positive, got {size}")
    if overlap < 0 or overlap >= size:
        raise ValueError(f"overlap must satisfy 0 <= overlap < size ({size}), got {overlap}")
    if len(text) <= size:
        return [text]
    step = size - overlap
    chunks: list[str] = []
    start = 0
    while start < len(text):
        chunks.append(text[start:start + size])
        if start + size >= len(text):
            break
        start += step
    return chunks


def file_sha256(path: PathLike) -> str:
    """Return the hex SHA-256 digest of the file at ``path``."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def ingest_file(store: "Store", path: PathLike, source: str, version: str) -> int:
    """Ingest one text file into ``store`` and return its ``doc_id``.

    The file is read as UTF-8 (invalid bytes replaced) and hashed; if a
    document with the same hash already exists, its id is returned without
    adding any chunks again.  Otherwise the text is split into overlapping
    chunks, each identified by the SHA-256 of its text, and stored via
    :meth:`~medverify.store.Store.add_chunks` (already-existing chunk ids
    are skipped by the store).
    """
    path = Path(path)
    doc_hash = file_sha256(path)
    existing = store.get_document_by_hash(doc_hash)
    if existing is not None:
        return int(existing["id"])
    doc_id = store.add_document(source, version, doc_hash)
    text = path.read_text(encoding="utf-8", errors="replace")
    chunk_dicts = [
        {
            "chunk_id": hashlib.sha256(piece.encode("utf-8")).hexdigest(),
            "text": piece,
            "seq": index,
        }
        for index, piece in enumerate(chunk_text(text))
    ]
    store.add_chunks(doc_id, chunk_dicts)
    return doc_id


def ingest_directory(
    store: "Store",
    dir: PathLike,
    source: str,
    version: str,
    suffixes: tuple[str, ...] = (".txt", ".md"),
) -> list[int]:
    """Ingest every file in ``dir`` matching ``suffixes`` (non-recursive).

    Files are processed in sorted filename order.  Returns the list of
    ``doc_id`` values, one per matched file (duplicates return their
    existing id via :func:`ingest_file`).
    """
    directory = Path(dir)
    doc_ids: list[int] = []
    for path in sorted(directory.iterdir()):
        if path.is_file() and path.suffix.lower() in suffixes:
            doc_ids.append(ingest_file(store, path, source, version))
    return doc_ids
