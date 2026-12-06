from __future__ import annotations

from pathlib import Path

import numpy as np
import pymupdf

from . import store

_ocr = None


def _engine():
    global _ocr
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR

        _ocr = RapidOCR()
    return _ocr


def parse_pages(spec: str, total: int) -> list[int]:
    if not (spec or "").strip():
        return list(range(1, total + 1))
    pages: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            left, right = part.split("-", 1)
            start, end = int(left), int(right)
            if start > end:
                start, end = end, start
            pages.update(range(start, end + 1))
        else:
            pages.add(int(part))
    return sorted(p for p in pages if 1 <= p <= total)


def _ocr_page(page: pymupdf.Page) -> str:
    pix = page.get_pixmap(dpi=200, colorspace=pymupdf.csRGB)
    image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    if pix.n == 4:
        image = image[:, :, :3]
    image = np.ascontiguousarray(image[:, :, ::-1])
    result, _ = _engine()(image)
    if not result:
        return ""
    if hasattr(result, "txts"):
        return "\n".join(result.txts)
    return "\n".join(str(item[1]) for item in result if len(item) > 1)


def extract_stream(data: bytes, label: str, pages_spec: str = "") -> list[dict]:
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        total = doc.page_count
        wanted = parse_pages(pages_spec, total)
        pages: list[dict] = []
        for number in wanted:
            page = doc[number - 1]
            text = page.get_text("text").strip()
            ocr = False
            if len(text) < 10:
                text = _ocr_page(page).strip()
                ocr = True
            pages.append({"page": number, "text": text, "ocr": ocr})
        store.index_pdf(label, len(data), pages)
        return pages
    finally:
        doc.close()


def render(label: str, pages: list[dict]) -> str:
    title = Path(label).name
    parts = [f"# {title}"]
    for page in pages:
        mark = "（OCR 识别）" if page.get("ocr") else ""
        parts.append(f"## 第 {page['page']} 页{mark}")
        parts.append(page.get("text") or "（本页没有可提取的文字）")
    return "\n\n".join(parts)