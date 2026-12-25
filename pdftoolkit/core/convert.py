"""PDF to Word (pdf2docx) and Office to PDF (LibreOffice, headless)."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from . import report
from .pdfops import PdfError, open_pdf
from ..paths import unique_path

CREATE_NO_WINDOW = 0x08000000


def looks_scanned(file: str) -> bool:
    doc = open_pdf(file)
    pages = range(min(doc.page_count, 5))
    chars = sum(len(doc[p].get_text("text").strip()) for p in pages)
    return chars < 20


def pdf_to_word(file: str, out: str, progress=None) -> tuple[str, str]:
    """Returns (output path, note for the user)."""
    from pdf2docx import Converter

    open_pdf(file)  # fails early with a friendly message if locked or damaged
    note = "Scanned pages — run OCR first for editable text" if looks_scanned(file) else ""
    out = unique_path(out)
    report(progress, 10, f"Converting {Path(file).name}")
    cv = Converter(file)
    try:
        cv.convert(out, start=0, end=None)
    finally:
        cv.close()
    return out, note


def office_to_pdf(file: str, out_dir: str, soffice: str | None, progress=None) -> str:
    if not soffice:
        raise PdfError("Word to PDF needs LibreOffice (free). Install it, then set its location in Settings.")
    src = Path(file)
    with tempfile.TemporaryDirectory() as tmp:
        profile = Path(tmp, "profile").as_uri()
        report(progress, 15, f"Converting {src.name}")
        cmd = [soffice, f"-env:UserInstallation={profile}", "--headless", "--norestore",
               "--convert-to", "pdf", "--outdir", tmp, str(src)]
        try:
            subprocess.run(cmd, capture_output=True, timeout=300, creationflags=CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise PdfError(f"Converting “{src.name}” took too long and was stopped.")
        produced = Path(tmp, src.stem + ".pdf")
        if not produced.exists():
            raise PdfError(f"LibreOffice could not convert “{src.name}”.")
        target = unique_path(Path(out_dir) / produced.name)
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        shutil.move(str(produced), target)
    return target
