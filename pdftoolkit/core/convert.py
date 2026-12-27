"""PDF to Word (own layout engine, with OCR for scanned pages) and Office to PDF (LibreOffice, headless)."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

import pymupdf

from . import report
from .pdfops import PdfError, open_pdf, parse_pages
from ..paths import unique_path

CREATE_NO_WINDOW = 0x08000000


def page_needs_ocr(page) -> bool:
    """A page is 'scanned' when it has almost no real text but a picture covering most of it."""
    text = page.get_text("text")
    visible = [c for c in text if not c.isspace()]
    bad = sum(1 for c in visible if c == "\ufffd")
    if visible and bad > 0.3 * len(visible):
        return True                     # text exists but can't be read (broken font encoding)
    if len(visible) >= 25:
        return False
    area = page.rect.get_area() or 1
    covered = 0.0
    try:
        for info in page.get_image_info():
            r = pymupdf.Rect(info["bbox"]) & page.rect
            if not r.is_empty:
                covered += r.get_area()
    except Exception:
        pass
    return covered >= 0.35 * area


def looks_scanned(file: str) -> bool:
    doc = open_pdf(file)
    pages = range(min(doc.page_count, 5))
    return all(page_needs_ocr(doc[p]) for p in pages)


def pdf_to_word(file: str, out: str, progress=None, pages: str | list[int] = "", langs: list[str] | None = None,
                force_ocr: bool | str = False, fix_rotation: bool = True) -> tuple[str, str]:
    """Convert a PDF (or an image) to an editable .docx that keeps its layout. Returns (output path, note).
    force_ocr: False = OCR only scanned pages, True = every page, "missing" = pages without real text."""
    from . import layout, ocr, word

    doc = open_pdf(file)
    if isinstance(pages, list):
        numbers = [p for p in pages if 0 <= p < doc.page_count]
    else:
        numbers = [p for g in parse_pages(pages, doc.page_count) for p in g]
    if not numbers:
        raise PdfError("No pages selected.")
    writer = word.Writer()
    ocr_pages = turned = 0
    lang = None
    name = Path(file).name
    for n, pno in enumerate(numbers):
        report(progress, 2 + n * 94 / len(numbers), f"Page {pno + 1} of {doc.page_count} · {name}")
        page = doc[pno]
        if force_ocr == "missing":
            needs = len(page.get_text("text").strip()) <= 50 or page_needs_ocr(page)
        else:
            needs = bool(force_ocr) or page_needs_ocr(page)
        if needs:
            lang = lang or ocr.check_languages(langs or ["eng"])
            if fix_rotation and ocr._straighten(page, lang, ocr.tessdata_dir()):
                turned += 1
            report(progress, 2 + (n + 0.3) * 94 / len(numbers), f"Reading text on page {pno + 1} (OCR) · {name}")
            helper, hp, tp = ocr.ocr_textpage(page, lang, 450)
            try:
                L = layout.analyse(page, ocr_textpage=tp, ocr_page=hp, photo=ocr.is_photo(page))
            finally:
                helper.close()
            ocr_pages += 1
        else:
            L = layout.analyse(page)
        word.assign_fonts(L)
        writer.add_page(L)
    report(progress, 97, "Saving")
    out = unique_path(out)
    writer.save(out)
    notes = []
    if ocr_pages:
        notes.append(f"text read with OCR on {ocr_pages} scanned page{'s' if ocr_pages > 1 else ''}")
    if turned:
        notes.append(f"{turned} turned upright")
    note = ", ".join(notes)
    return out, note[:1].upper() + note[1:]


BUILT_IN_WORD = (".docx", ".docm", ".dotx")


def office_to_pdf(file: str, out_dir: str, soffice: str | None, progress=None) -> str:
    """LibreOffice when it's installed (most faithful); otherwise, or if it fails, the built-in
    converter for Word files. Only older formats (.doc, .odt, .rtf) really need LibreOffice."""
    from .docx_render import docx_to_pdf
    src = Path(file)
    builtin = src.suffix.lower() in BUILT_IN_WORD
    if not soffice:
        if builtin:
            return docx_to_pdf(file, out_dir, progress)
        raise PdfError(f"“{src.name}” is a {src.suffix} file: converting it needs LibreOffice (free). "
                       "Save it as .docx in Word, or install LibreOffice and set it in Settings.")
    try:
        return _libreoffice_to_pdf(file, out_dir, soffice, progress)
    except PdfError:
        if builtin:
            return docx_to_pdf(file, out_dir, progress)
        raise


def _libreoffice_to_pdf(file: str, out_dir: str, soffice: str, progress=None) -> str:
    src = Path(file)
    from ..paths import data_dir
    # a lasting LibreOffice profile: building a new one costs ~15 seconds on every conversion
    profile = (data_dir() / "libreoffice-profile").as_uri()
    with tempfile.TemporaryDirectory() as tmp:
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
