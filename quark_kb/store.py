from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from . import config


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init() -> None:
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS docs (
                source TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                local_path TEXT,
                size INTEGER,
                duration REAL,
                pages INTEGER,
                sha256 TEXT,
                model TEXT,
                updated_at TEXT
            );
            CREATE TABLE IF NOT EXISTS chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source TEXT NOT NULL,
                kind TEXT NOT NULL,
                locator TEXT NOT NULL,
                page INTEGER,
                start REAL,
                "end" REAL,
                ocr INTEGER DEFAULT 0,
                text TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_chunks_source ON chunks(source);
            CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                text, content='chunks', content_rowid='id', tokenize='trigram'
            );
            CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
                INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
            END;
            CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
                INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
            END;
            """
        )


def upsert_doc(source: str, kind: str, **fields) -> None:
    fields = {k: v for k, v in fields.items() if v is not None}
    fields["updated_at"] = datetime.now().isoformat(timespec="seconds")
    columns = ["source", "kind", *fields]
    values = [source, kind, *fields.values()]
    placeholders = ",".join("?" for _ in columns)
    updates = ",".join(f"{c}=excluded.{c}" for c in columns[1:])
    with connect() as conn:
        conn.execute(
            f"INSERT INTO docs ({','.join(columns)}) VALUES ({placeholders}) "
            f"ON CONFLICT(source) DO UPDATE SET {updates}",
            values,
        )


def replace_chunks(source: str, kind: str, chunks: list[dict]) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM chunks WHERE source = ?", (source,))
        conn.executemany(
            """
            INSERT INTO chunks (source, kind, locator, page, start, "end", ocr, text)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    source,
                    kind,
                    c["locator"],
                    c.get("page"),
                    c.get("start"),
                    c.get("end"),
                    1 if c.get("ocr") else 0,
                    c["text"],
                )
                for c in chunks
                if c.get("text", "").strip()
            ],
        )


def _split_text(text: str, size: int = 1500) -> list[str]:
    text = text.strip()
    if len(text) <= size:
        return [text] if text else []
    return [text[i : i + size] for i in range(0, len(text), size)]


def index_pdf(remote: str, size: int, pages: list[dict]) -> None:
    chunks = []
    for page in pages:
        for piece in _split_text(page.get("text", "")):
            chunks.append(
                {
                    "locator": f"p.{page['page']}",
                    "page": page["page"],
                    "text": piece,
                    "ocr": page.get("ocr", False),
                }
            )
    replace_chunks(remote, "pdf", chunks)
    upsert_doc(
        remote,
        "pdf",
        size=size,
        pages=max((p["page"] for p in pages), default=None),
    )


def index_plain_text(source: str, text: str, kind: str = "transcript") -> int:
    paragraphs = [line.strip() for line in text.splitlines() if line.strip()]
    chunks: list[dict] = []
    for index, paragraph in enumerate(paragraphs, 1):
        pieces = _split_text(paragraph, 1500)
        for piece_index, piece in enumerate(pieces, 1):
            locator = f"第 {index} 段" + (f"·{piece_index}" if len(pieces) > 1 else "")
            chunks.append({"locator": locator, "text": piece})
    replace_chunks(source, kind, chunks)
    upsert_doc(source, kind, size=len(text.encode("utf-8")))
    return len(chunks)


def get_doc_text(source: str) -> str:
    with connect() as conn:
        rows = conn.execute(
            "SELECT text FROM chunks WHERE source = ? ORDER BY id", (source,)
        ).fetchall()
    return "\n\n".join(row["text"] for row in rows)


def has_doc(source: str) -> bool:
    with connect() as conn:
        return conn.execute("SELECT 1 FROM docs WHERE source = ?", (source,)).fetchone() is not None


def _fts_query(query: str) -> str:
    terms = [t for t in query.split() if t]
    return " AND ".join('"' + t.replace('"', '""') + '"' for t in terms)


def search(query: str, k: int = 8, source: str = "") -> list[dict]:
    query = (query or "").strip()
    if not query:
        return []
    sql_extra = " AND c.source = ?" if source else ""
    params: list = [source] if source else []
    try:
        if len(query) < 3:
            raise sqlite3.OperationalError("short query")
        sql = (
            "SELECT c.source, c.kind, c.locator, c.page, c.start, c.\"end\", c.ocr, c.text, "
            "bm25(chunks_fts) AS rank FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid "
            f"WHERE chunks_fts MATCH ?{sql_extra} ORDER BY rank LIMIT ?"
        )
        with connect() as conn:
            rows = conn.execute(sql, [_fts_query(query), *params, k]).fetchall()
    except sqlite3.OperationalError:
        sql = (
            "SELECT c.source, c.kind, c.locator, c.page, c.start, c.\"end\", c.ocr, c.text, "
            "0.0 AS rank FROM chunks c "
            f"WHERE c.text LIKE ?{sql_extra} ORDER BY length(c.text) LIMIT ?"
        )
        with connect() as conn:
            rows = conn.execute(sql, [f"%{query}%", *params, k]).fetchall()
    return [dict(row) for row in rows]


def stats() -> dict:
    with connect() as conn:
        docs = conn.execute("SELECT COUNT(*) AS n FROM docs").fetchone()["n"]
        chunks = conn.execute("SELECT COUNT(*) AS n FROM chunks").fetchone()["n"]
        size = conn.execute("SELECT COALESCE(SUM(size), 0) AS n FROM docs").fetchone()["n"]
        by_kind = {
            row["kind"]: row["n"]
            for row in conn.execute("SELECT kind, COUNT(*) AS n FROM docs GROUP BY kind")
        }
    return {"docs": docs, "chunks": chunks, "bytes": size, "by_kind": by_kind}


def list_docs() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT d.*, (SELECT COUNT(*) FROM chunks c WHERE c.source = d.source) AS chunks "
            "FROM docs d ORDER BY d.updated_at DESC"
        ).fetchall()
    return [dict(row) for row in rows]


def delete_source(source: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM chunks WHERE source = ?", (source,))
        conn.execute("DELETE FROM docs WHERE source = ?", (source,))


init()