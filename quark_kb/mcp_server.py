from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from . import pdf, quark_api, search as search_mod, store

mcp = MCPServer(
    "quark-kb",
    instructions=(
        "Read study materials directly from the user's Quark Cloud Drive without keeping local copies. "
        "For videos, use the transcript exported by Quark (a *_文稿.txt file in the cloud); "
        "call quark_transcript with the video name or path. For PDFs, call pdf_read. "
        "Then use kb_search to query everything already indexed."
    ),
)

MAX_OUTPUT = 40000


def _error(message: str, **extra) -> dict:
    return {"error": message, **extra}


@mcp.tool()
def quark_list_transcripts(keyword: str, limit: int = 10) -> dict:
    """Find Quark-exported transcript files (*_文稿.txt) by course or video name.

    The user must first click "导出文稿" in the Quark player; the export lands in the
    same cloud folder as the video.
    """
    try:
        items = quark_api.find_transcripts(keyword, limit=limit)
        return {
            "keyword": keyword,
            "count": len(items),
            "items": [
                {
                    "file_name": item.get("file_name"),
                    "fid": item.get("fid"),
                    "size": item.get("size"),
                    "pdir_fid": item.get("pdir_fid"),
                }
                for item in items
            ],
        }
    except Exception as exc:
        return _error(str(exc))


@mcp.tool()
def quark_transcript(query: str, force: bool = False) -> dict:
    """Index a Quark-exported transcript without downloading the video.

    query can be a video path/name, or a keyword such as a lecture title.
    The *_文稿.txt file is read through the system temp directory and deleted immediately;
    only its text is kept in the local index. force=true re-reads a transcript already indexed.
    """
    try:
        match, candidates = quark_api.resolve_transcript(query)
        alternatives = [
            item.get("file_name")
            for item in candidates
            if item.get("file_name") != (match or {}).get("file_name")
        ][:5]
        if not match:
            return _error(
                "没有找到对应的 _文稿.txt。请先在夸克播放器里点“导出文稿”，再试一次。",
                candidates=alternatives,
            )
        name = match.get("file_name") or "transcript.txt"
        if not force and store.has_doc(name):
            text = store.get_doc_text(name)
            return {
                "source": name,
                "fid": match.get("fid"),
                "cached": True,
                "chars": len(text),
                "citation": f"[夸克:{name}]",
                "preview": text[:1500],
                "alternatives": alternatives,
            }
        data = quark_api.download_temp(match["fid"], ".txt")
        text = quark_api.decode_text(data)
        chunks = store.index_plain_text(name, text, "transcript")
        return {
            "source": name,
            "fid": match.get("fid"),
            "cached": False,
            "chars": len(text),
            "chunks": chunks,
            "citation": f"[夸克:{name}]",
            "preview": text[:1500],
            "alternatives": alternatives,
            "note": "文稿已入库，临时文件已删除；原始视频未下载。",
        }
    except Exception as exc:
        return _error(str(exc))


@mcp.tool()
def pdf_read(quark_path: str, pages: str = "") -> dict:
    """Read a PDF directly from Quark without saving it locally.

    quark_path can be a full path, a file name, or a 32-character fid.
    pages is like "1-5,8" or empty for all pages. Scanned pages are OCR'd.
    The PDF is streamed into memory; only extracted text is indexed.
    """
    try:
        match = quark_api.resolve_file(quark_path)
        if not match:
            return _error("没有找到这个 PDF，请检查路径或文件名")
        name = match.get("file_name") or "document.pdf"
        if not name.lower().endswith(".pdf"):
            return _error(f"这不是 PDF：{name}")
        data = quark_api.download_temp(match["fid"], ".pdf")
        selected = pdf.extract_stream(data, name, pages)
        markdown = pdf.render(name, selected)
        truncated = len(markdown) > MAX_OUTPUT
        return {
            "source": name,
            "fid": match.get("fid"),
            "pages": [p["page"] for p in selected],
            "ocr_pages": [p["page"] for p in selected if p.get("ocr")],
            "truncated": truncated,
            "markdown": markdown[:MAX_OUTPUT]
            + ("\n\n……（输出已截断，请用 pages 参数分段阅读）" if truncated else ""),
            "note": "PDF 仅临时读取，未保留本地文件。",
        }
    except Exception as exc:
        return _error(str(exc))


@mcp.tool()
def kb_search(query: str, k: int = 8, source: str = "") -> dict:
    """Full-text search over every transcript and PDF page already indexed.

    Each hit includes a citation such as [夸克:/课程/x.pdf p.42] or
    [夸克:/课程/x_文稿.txt 第 3 段].
    """
    try:
        return search_mod.search(query, k=k, source=source)
    except Exception as exc:
        return _error(str(exc))


@mcp.tool()
def kb_read(source: str) -> dict:
    """Return the indexed text of one source (transcript or PDF)."""
    try:
        text = store.get_doc_text(source)
        if not text:
            return _error("这个来源还没有入库")
        return {
            "source": source,
            "chars": len(text),
            "truncated": len(text) > MAX_OUTPUT,
            "text": text[:MAX_OUTPUT],
        }
    except Exception as exc:
        return _error(str(exc))


@mcp.tool()
def kb_status() -> dict:
    """Show indexed sources and storage size. No original media or PDFs are kept locally."""
    try:
        info = store.stats()
        info["sources"] = [
            {
                "source": doc["source"],
                "kind": doc["kind"],
                "chunks": doc["chunks"],
                "updated_at": doc["updated_at"],
            }
            for doc in store.list_docs()
        ]
        return info
    except Exception as exc:
        return _error(str(exc))


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()