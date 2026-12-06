from __future__ import annotations

from . import store


def _citation(row: dict) -> str:
    locator = row.get("locator") or ""
    return f"[夸克:{row['source']} {locator}]".strip()


def search(query: str, k: int = 8, source: str = "") -> dict:
    rows = store.search(query, k=k, source=source)
    hits = []
    for row in rows:
        hits.append(
            {
                "citation": _citation(row),
                "source": row["source"],
                "kind": row["kind"],
                "locator": row.get("locator"),
                "page": row.get("page"),
                "start": row.get("start"),
                "end": row.get("end"),
                "ocr": bool(row.get("ocr")),
                "text": row.get("text", ""),
            }
        )
    return {"query": query, "count": len(hits), "hits": hits}