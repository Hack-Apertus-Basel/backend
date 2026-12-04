"""JSON cache files: UTF-8, written atomically, and a damaged file counts as a cache miss."""

import json
import os
from pathlib import Path


def read_cache(path: Path) -> dict | None:
    """The cached dict, or None when the file is missing, not UTF-8 or not valid JSON."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def write_cache(path: Path, data: dict) -> None:
    """Write to a temporary file, then rename, so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
