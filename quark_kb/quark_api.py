from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import requests

from . import config

CONFIG_PATH = Path(
    os.environ.get("GOQUARK_CONFIG", str(Path.home() / ".config" / "goquark" / "config.json"))
)
DRIVE_BASE = "https://drive-pc.quark.cn"
NOTE_BASE = "https://quick-note.quark.cn"
COMMON = {"pr": "ucpro", "fr": "pc", "sys": "win32", "ve": "4.2.7.457"}


class QuarkApiError(RuntimeError):
    pass


def _session() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8")).get("session", {})
    except Exception as exc:
        raise QuarkApiError(f"读取 GoQuark 登录态失败：{exc}") from exc


def _cookie_header() -> str:
    cookies = _session().get("cookies") or {}
    pairs: list[str] = []
    if isinstance(cookies, dict):
        for name, value in cookies.items():
            if isinstance(value, dict):
                value = value.get("value") or value.get("val")
            if value is not None:
                pairs.append(f"{name}={value}")
    elif isinstance(cookies, list):
        for item in cookies:
            if isinstance(item, dict) and item.get("name"):
                pairs.append(f"{item['name']}={item.get('value', '')}")
    return "; ".join(pairs)


def _headers() -> dict:
    return {
        "Cookie": _cookie_header(),
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) QuarkPC/4.2.7.457 Chrome/120.0.0.0 Safari/537.36",
        "Content-Type": "application/json",
        "Origin": "https://pan.quark.cn",
        "Referer": "https://pan.quark.cn/",
    }


def _get(url: str, params: dict | None = None, timeout: int = 30) -> dict:
    merged = {"req_id": uuid.uuid4().hex, **COMMON, **(params or {})}
    response = requests.get(url, params=merged, headers=_headers(), timeout=timeout)
    if response.status_code != 200:
        raise QuarkApiError(f"HTTP {response.status_code}: {response.text[:300]}")
    data = response.json()
    if data.get("code") not in (0, 200):
        raise QuarkApiError(f"code={data.get('code')} message={data.get('message')}")
    return data


def _post(url: str, body: dict | None = None, params: dict | None = None, timeout: int = 30) -> dict:
    merged = {"req_id": uuid.uuid4().hex, **COMMON, **(params or {})}
    response = requests.post(url, params=merged, headers=_headers(), json=body or {}, timeout=timeout)
    if response.status_code != 200:
        raise QuarkApiError(f"HTTP {response.status_code}: {response.text[:300]}")
    data = response.json()
    if data.get("code") not in (0, 200):
        raise QuarkApiError(f"code={data.get('code')} message={data.get('message')}")
    return data


def search_files(keyword: str, size: int = 20) -> list[dict]:
    data = _get(
        f"{DRIVE_BASE}/1/clouddrive/file/search",
        {"keyword": keyword, "_page": 1, "_size": size, "_fetch_total": 1},
    )
    return (data.get("data") or {}).get("list", []) or []


def file_info(fid: str) -> dict:
    data = _get(f"{DRIVE_BASE}/1/clouddrive/file/info", {"fid": fid})
    return data.get("data") or {}


VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".flv", ".wmv", ".m4v", ".ts", ".webm"}


def _is_fid(value: str) -> bool:
    return len(value) == 32 and all(ch in "0123456789abcdef" for ch in value.lower())


def find_transcripts(keyword: str, limit: int = 10) -> list[dict]:
    items = search_files(keyword, size=max(20, limit * 5))
    return [
        item
        for item in items
        if (item.get("file_name") or "").endswith(("_文稿.txt", "_文稿"))
    ][:limit]


def resolve_transcript(query: str) -> tuple[dict | None, list[dict]]:
    query = (query or "").strip()
    name = Path(query.replace("\\", "/")).name
    if name.endswith(("_文稿.txt", "_文稿")):
        target = name
    else:
        suffix = Path(name).suffix.lower()
        stem = Path(name).stem if suffix in VIDEO_EXTS or suffix == ".pdf" else name
        target = f"{stem}_文稿.txt"
    keyword = target[:-4] if target.endswith(".txt") else target
    items = search_files(keyword, size=50)
    transcripts = [
        item
        for item in items
        if (item.get("file_name") or "").endswith(("_文稿.txt", "_文稿"))
    ]
    for item in transcripts:
        if item.get("file_name") == target:
            return item, transcripts
    stem = target.replace("_文稿.txt", "").replace("_文稿", "")
    for item in transcripts:
        if stem in (item.get("file_name") or ""):
            return item, transcripts
    return None, transcripts


def list_path(path: str) -> list[dict]:
    proc = subprocess.run(
        [str(config.GOQUARK), "ls", path, "--json"],
        cwd=str(config.ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    if proc.returncode != 0:
        raise QuarkApiError(f"列目录失败：{(proc.stderr or proc.stdout or '')[-300:]}")
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise QuarkApiError(f"列目录返回无法解析：{proc.stdout[:200]}") from exc
    return data.get("list", []) or []


def resolve_file(query: str) -> dict | None:
    query = (query or "").strip().replace("\\", "/")
    if _is_fid(query):
        return {"fid": query, "file_name": query}
    name = Path(query).name
    if query.startswith("/") and query != "/":
        parent = query.rsplit("/", 1)[0] or "/"
        for item in list_path(parent):
            if item.get("file_name") == name and not item.get("dir"):
                return item
    items = search_files(name, size=30)
    exact = [
        item
        for item in items
        if item.get("file_name") == name and not item.get("dir")
    ]
    if len(exact) == 1:
        return exact[0]
    return None


def list_dir(pdir_fid: str, size: int = 200) -> list[dict]:
    data = _get(
        f"{DRIVE_BASE}/1/clouddrive/file",
        {"pdir_fid": pdir_fid, "_page": 1, "_size": size, "_fetch_total": 1},
    )
    return (data.get("data") or {}).get("list", []) or []


def get_video_record(video_fid: str) -> dict:
    data = _get(f"{NOTE_BASE}/ai/video/record/get", {"video_fid": video_fid})
    return data.get("data") or data


def download_bytes(fid: str, timeout: int = 180) -> tuple[bytes, dict]:
    data = _post(f"{DRIVE_BASE}/1/clouddrive/file/download", {"fids": [fid]}).get("data") or []
    if not data:
        raise QuarkApiError("文件不存在或无法下载")
    item = data[0]
    url = item.get("download_url")
    if not url:
        raise QuarkApiError("没有拿到下载地址")
    response = requests.get(url, headers=_headers(), timeout=timeout)
    if response.status_code != 200:
        raise QuarkApiError(f"下载失败 HTTP {response.status_code}")
    return response.content, item


def decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def download_temp(remote_or_fid: str, suffix: str = "") -> bytes:
    """Download through GoQuark into the system temp dir, read it, then delete it."""
    if not config.GOQUARK.is_file():
        raise QuarkApiError(f"找不到 GoQuark：{config.GOQUARK}")
    workdir = Path(tempfile.mkdtemp(prefix="quark-kb-"))
    target = workdir / f"download{suffix}"
    try:
        proc = subprocess.run(
            [str(config.GOQUARK), "download", remote_or_fid, str(target)],
            cwd=str(config.ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=900,
        )
        if proc.returncode != 0:
            raise QuarkApiError(f"下载失败：{(proc.stderr or proc.stdout or '')[-400:]}")
        deadline = time.time() + 120
        last_size = -1
        stable_since = None
        while time.time() < deadline:
            if target.is_file() and target.stat().st_size > 0:
                size = target.stat().st_size
                if size == last_size:
                    stable_since = stable_since or time.time()
                    if time.time() - stable_since >= 1:
                        break
                else:
                    last_size = size
                    stable_since = None
            time.sleep(0.5)
        if not target.is_file() or target.stat().st_size == 0:
            raise QuarkApiError("下载命令结束但没有找到文件")
        return target.read_bytes()
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _walk(node, out: list[dict]) -> None:
    if isinstance(node, dict):
        start = node.get("start", node.get("start_time", node.get("startTime")))
        end = node.get("end", node.get("end_time", node.get("endTime")))
        text = node.get("text", node.get("content", node.get("sentence", node.get("word"))))
        if start is not None and text:
            try:
                out.append({"start": float(start), "end": float(end or start), "text": str(text)})
            except (TypeError, ValueError):
                pass
        for value in node.values():
            _walk(value, out)
    elif isinstance(node, list):
        for value in node:
            _walk(value, out)


def extract_text_and_segments(record: dict) -> dict:
    segments: list[dict] = []
    _walk(record, segments)
    segments.sort(key=lambda s: s["start"])

    def collect_text(node) -> list[str]:
        found: list[str] = []
        if isinstance(node, dict):
            for key, value in node.items():
                if key in ("text", "transcript", "content", "asr_text") and isinstance(value, str) and value.strip():
                    found.append(value.strip())
                else:
                    found.extend(collect_text(value))
        elif isinstance(node, list):
            for value in node:
                found.extend(collect_text(value))
        return found

    text = "\n".join(dict.fromkeys(collect_text(record)))
    return {"segments": segments, "text": text}


def shape() -> dict:
    session = _session()
    cookies = session.get("cookies")
    info = {"session_keys": sorted(session.keys()), "cookies_type": type(cookies).__name__}
    if isinstance(cookies, dict):
        info["cookie_count"] = len(cookies)
        info["value_types"] = sorted({type(v).__name__ for v in cookies.values()})
    elif isinstance(cookies, list):
        info["cookie_count"] = len(cookies)
        info["item_keys"] = sorted({k for item in cookies if isinstance(item, dict) for k in item})
    return info


def main() -> None:
    if len(sys.argv) < 2:
        print("usage: quark_api.py shape|search <kw>|record <fid>")
        return
    cmd = sys.argv[1]
    if cmd == "shape":
        print(json.dumps(shape(), ensure_ascii=False, indent=2))
    elif cmd == "search":
        items = search_files(sys.argv[2], size=int(sys.argv[3]) if len(sys.argv) > 3 else 20)
        for item in items:
            print(json.dumps(
                {
                    "file_name": item.get("file_name"),
                    "fid": item.get("fid"),
                    "pdir_fid": item.get("pdir_fid"),
                    "dir": item.get("dir"),
                    "size": item.get("size"),
                    "path": item.get("path"),
                },
                ensure_ascii=False,
            ))
    elif cmd == "info":
        info = file_info(sys.argv[2])
        print(json.dumps(
            {k: info.get(k) for k in ("file_name", "fid", "pdir_fid", "dir", "size", "path", "updated_at")},
            ensure_ascii=False,
            indent=2,
        ))
    elif cmd == "list":
        for item in list_dir(sys.argv[2]):
            print(json.dumps(
                {
                    "file_name": item.get("file_name"),
                    "fid": item.get("fid"),
                    "dir": item.get("dir"),
                    "size": item.get("size"),
                },
                ensure_ascii=False,
            ))
    elif cmd == "record":
        record = get_video_record(sys.argv[2])
        print("top keys:", sorted(record.keys()) if isinstance(record, dict) else type(record).__name__)
        parsed = extract_text_and_segments(record)
        print("segments:", len(parsed["segments"]), "text chars:", len(parsed["text"]))
        print(json.dumps(parsed["segments"][:5], ensure_ascii=False, indent=2))
        print(parsed["text"][:1500])
    else:
        print("unknown command")


if __name__ == "__main__":
    main()