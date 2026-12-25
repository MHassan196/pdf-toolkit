"""Saved preferences and the recent-files list (stored in the Windows registry by Qt)."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from PySide6.QtCore import QSettings

from . import APP_NAME, APP_ORG

_s = None


def store() -> QSettings:
    global _s
    if _s is None:
        test_file = os.environ.get("PDFTOOLKIT_SETTINGS_FILE")   # tests keep their history out of the real app
        _s = QSettings(test_file, QSettings.IniFormat) if test_file else QSettings(APP_ORG, APP_NAME)
    return _s


def get(key: str, default=None):
    v = store().value(key, default)
    if isinstance(default, bool) and isinstance(v, str):
        return v.lower() == "true"
    return v


def put(key: str, value):
    store().setValue(key, value)


def recent() -> list[dict]:
    try:
        items = json.loads(get("recent", "[]"))
    except (TypeError, ValueError):
        items = []
    return [i for i in items if isinstance(i, dict) and "path" in i]


def add_recent(paths: list[str], tool: str):
    items = recent()
    now = time.time()
    for p in paths:
        items = [i for i in items if i["path"] != p]
        items.insert(0, {"path": p, "tool": tool, "time": now})
    put("recent", json.dumps(items[:40]))


def clear_recent():
    put("recent", "[]")


def ago(ts: float) -> str:
    d = time.time() - ts
    if d < 60:
        return "Just now"
    if d < 3600:
        m = int(d // 60)
        return f"{m} min ago"
    if d < 86400:
        h = int(d // 3600)
        return f"{h} hour{'s' if h > 1 else ''} ago"
    if d < 172800:
        return "Yesterday"
    return time.strftime("%d %b %Y", time.localtime(ts))


def human_size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024


def file_size(path: str) -> str:
    try:
        return human_size(Path(path).stat().st_size)
    except OSError:
        return ""
