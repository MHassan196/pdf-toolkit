"""Finding bundled tools (Tesseract, LibreOffice) and app folders."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from . import APP_NAME


def app_dir() -> Path:
    """Folder holding the app's bundled files (works from source and from the .exe)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def exe_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return app_dir()


def _writable(d: Path) -> bool:
    try:
        d.mkdir(parents=True, exist_ok=True)
        probe = d / ".write_test"
        probe.write_text("ok")
        probe.unlink()
        return True
    except OSError:
        return False


def data_dir() -> Path:
    """Writable folder for OCR languages and logs.

    Uses a 'data' folder next to the app when possible (keeps everything on the
    drive the app is installed on), otherwise the user's AppData folder.
    """
    local = exe_dir() / "data"
    if _writable(local):
        return local
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    d = Path(base) / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def _first_existing(candidates) -> str | None:
    for c in candidates:
        if c and Path(c).is_file():
            return str(c)
    return None


def find_soffice(override: str | None = None) -> str | None:
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    return _first_existing([
        override,
        r"D:\Apps\LibreOffice\program\soffice.exe",
        Path(pf) / "LibreOffice" / "program" / "soffice.exe",
        Path(pf86) / "LibreOffice" / "program" / "soffice.exe",
        shutil.which("soffice"),
    ])


def unique_path(path: str | Path) -> str:
    """Return path, or 'name (1).ext' etc. if it already exists."""
    p = Path(path)
    if not p.exists():
        return str(p)
    i = 1
    while True:
        cand = p.with_name(f"{p.stem} ({i}){p.suffix}")
        if not cand.exists():
            return str(cand)
        i += 1
