from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DB_PATH = DATA / "kb.sqlite3"
GOQUARK = ROOT / "tools" / "goquark.exe"

DATA.mkdir(parents=True, exist_ok=True)