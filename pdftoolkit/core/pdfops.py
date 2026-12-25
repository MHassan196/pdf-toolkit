"""Merge, split, compress, organize, protect, page numbers, image conversion."""
from __future__ import annotations

import secrets
from pathlib import Path

import pymupdf

from . import IMAGE_EXT, report
from ..paths import unique_path


class PdfError(Exception):
    """A problem the user can fix (wrong password, bad page range...)."""


def open_pdf(path: str, password: str | None = None) -> pymupdf.Document:
    """Open a PDF (or an image as a one-page PDF) from memory, so the file is not locked."""
    p = Path(path)
    if p.suffix.lower() in IMAGE_EXT:
        img = pymupdf.open(str(p))
        doc = pymupdf.open("pdf", img.convert_to_pdf())
        img.close()
        return doc
    try:
        doc = pymupdf.open("pdf", p.read_bytes())
    except Exception as e:  # damaged or not a PDF
        raise PdfError(f"“{p.name}” could not be opened as a PDF ({e}).") from e
    if doc.needs_pass:
        if not password or not doc.authenticate(password):
            raise PdfError(f"“{p.name}” is password protected. Use Unlock PDF first.")
    return doc


def save(doc: pymupdf.Document, out: str, **kw) -> str:
    out = unique_path(out)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    opts = dict(garbage=3, deflate=True)
    opts.update(kw)
    doc.save(out, **opts)
    return out


def parse_pages(text: str, count: int) -> list[list[int]]:
    """'1-3, 5, 8-' -> [[0,1,2],[4],[7..count-1]] (0-based). 'all' or '' -> one group with every page."""
    text = (text or "").strip().lower()
    if text in ("", "all"):
        return [list(range(count))]
    groups = []
    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            if "-" in part:
                a, b = part.split("-", 1)
                start = int(a) if a.strip() else 1
                end = int(b) if b.strip() else count
            else:
                start = end = int(part)
        except ValueError:
            raise PdfError(f"“{part}” is not a page number or range. Use something like 1-3, 5, 8-.")
        if start < 1 or end > count or start > end:
            raise PdfError(f"Pages “{part}” are outside this document (it has {count} pages).")
        groups.append(list(range(start - 1, end)))
    if not groups:
        raise PdfError("Enter at least one page or range.")
    return groups


def page_count(path: str) -> int:
    try:
        return open_pdf(path).page_count
    except Exception:
        return 0


# ---------------------------------------------------------------- merge / split

def merge(files: list[str], out: str, bookmarks: bool = True, progress=None,
          pages: dict[str, list[int]] | None = None) -> str:
    """Join files in order. pages: optional {file: [0-based page numbers]} to take only some pages."""
    result = pymupdf.open()
    toc = []
    for i, f in enumerate(files):
        report(progress, i * 100 / len(files), f"Adding {Path(f).name}")
        src = open_pdf(f)
        start = result.page_count
        chosen = (pages or {}).get(f)
        if chosen:
            for pno in chosen:
                result.insert_pdf(src, from_page=pno, to_page=pno)
        else:
            result.insert_pdf(src)
        if bookmarks:
            toc.append([1, Path(f).stem, start + 1])
        src.close()
    if bookmarks and toc:
        result.set_toc(toc)
    report(progress, 95, "Saving")
    return save(result, out)


def split_groups(n: int, mode: str = "every", ranges: str = "", chunk: int = 1,
                 selected: list[int] | None = None, separate: bool = False) -> list[list[int]]:
    """Which pages go into which output file (0-based)."""
    if mode == "ranges":
        return parse_pages(ranges, n)
    if mode == "chunks":
        chunk = max(1, int(chunk))
        return [list(range(i, min(i + chunk, n))) for i in range(0, n, chunk)]
    if mode == "select":
        sel = sorted(set(selected or []))
        if not sel:
            raise PdfError("Select at least one page to extract.")
        return [[p] for p in sel] if separate else [sel]
    return [[i] for i in range(n)]


def split(file: str, out_dir: str, mode: str = "every", ranges: str = "", chunk: int = 1, progress=None,
          selected: list[int] | None = None, separate: bool = False) -> list[str]:
    doc = open_pdf(file)
    n = doc.page_count
    stem = Path(file).stem
    groups = split_groups(n, mode, ranges, chunk, selected, separate)
    outs = []
    for gi, g in enumerate(groups):
        report(progress, gi * 100 / len(groups), f"Writing part {gi + 1} of {len(groups)}")
        part = pymupdf.open()
        for pno in g:
            part.insert_pdf(doc, from_page=pno, to_page=pno)
        contiguous = g == list(range(g[0], g[-1] + 1))
        label = (f"p{g[0] + 1}" if len(g) == 1 else f"p{g[0] + 1}-{g[-1] + 1}" if contiguous
                 else f"{len(g)}_pages")
        outs.append(save(part, str(Path(out_dir) / f"{stem}_{label}.pdf")))
        part.close()
    return outs


# ---------------------------------------------------------------- compress

COMPRESS_LEVELS = {
    "light": (None, 85),      # only clean up the file structure
    "balanced": (150, 70),
    "strong": (96, 50),
}


def compress(file: str, out: str, level: str = "balanced", progress=None) -> tuple[str, int, int]:
    before = Path(file).stat().st_size
    doc = open_pdf(file)
    dpi, quality = COMPRESS_LEVELS.get(level, COMPRESS_LEVELS["balanced"])
    if dpi and hasattr(doc, "rewrite_images"):
        report(progress, 20, "Shrinking images")
        doc.rewrite_images(dpi_threshold=dpi + 30, dpi_target=dpi, quality=quality)
    report(progress, 80, "Saving")
    out = save(doc, out, garbage=4, deflate=True, clean=True)
    return out, before, Path(out).stat().st_size


# ---------------------------------------------------------------- organize

def organize(file: str, out: str, rotate_pages: str = "", angle: int = 0, delete_pages: str = "",
             progress=None) -> str:
    doc = open_pdf(file)
    n = doc.page_count
    if angle:
        for pno in sorted({p for g in parse_pages(rotate_pages, n) for p in g}):
            page = doc[pno]
            page.set_rotation((page.rotation + angle) % 360)
    if delete_pages.strip():
        dels = sorted({p for g in parse_pages(delete_pages, n) for p in g})
        if len(dels) >= n:
            raise PdfError("You can’t delete every page.")
        doc.delete_pages(dels)
    report(progress, 90, "Saving")
    return save(doc, out)


def rearrange(file: str, out: str, order: list[tuple[int, int]], progress=None) -> str:
    """Build a new PDF from (0-based page, extra rotation) pairs: reorder, rotate and drop pages at once."""
    if not order:
        raise PdfError("You can’t remove every page.")
    src = open_pdf(file)
    doc = pymupdf.open()
    for i, (pno, rot) in enumerate(order):
        if i % 20 == 0:
            report(progress, i * 90 / len(order), f"Page {i + 1} of {len(order)}")
        doc.insert_pdf(src, from_page=pno, to_page=pno)
        if rot:
            page = doc[-1]
            page.set_rotation((page.rotation + rot) % 360)
    report(progress, 92, "Saving")
    return save(doc, out)


# ---------------------------------------------------------------- security

def protect(file: str, out: str, password: str, allow_print: bool = True, allow_copy: bool = False,
            progress=None) -> str:
    if not password:
        raise PdfError("Enter a password.")
    doc = open_pdf(file)
    perms = pymupdf.PDF_PERM_ACCESSIBILITY
    if allow_print:
        perms |= pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_PRINT_HQ
    if allow_copy:
        perms |= pymupdf.PDF_PERM_COPY
    owner = secrets.token_urlsafe(24)  # restrictions only hold if the owner password differs
    report(progress, 70, "Encrypting")
    return save(doc, out, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=password, owner_pw=owner,
                permissions=perms)


def unlock(file: str, out: str, password: str = "", progress=None) -> str:
    doc = pymupdf.open("pdf", Path(file).read_bytes())
    if not doc.is_encrypted and not doc.needs_pass:
        raise PdfError(f"“{Path(file).name}” is not password protected.")
    if doc.needs_pass and not doc.authenticate(password or ""):
        raise PdfError(f"Wrong password for “{Path(file).name}”.")
    report(progress, 70, "Removing password")
    return save(doc, out, encryption=pymupdf.PDF_ENCRYPT_NONE)


# ---------------------------------------------------------------- page numbers

NUMBER_FORMATS = {
    "n": "{n}",
    "page_n": "Page {n}",
    "page_n_of": "Page {n} of {total}",
    "n_slash": "{n} / {total}",
}


def page_numbers(file: str, out: str, position: str = "bottom-center", fmt: str = "n", start: int = 1,
                 size: int = 10, progress=None) -> str:
    doc = open_pdf(file)
    total = doc.page_count + start - 1
    pattern = NUMBER_FORMATS.get(fmt, "{n}")
    vertical, horizontal = position.split("-")
    align = {"left": 0, "center": 1, "right": 2}[horizontal]
    for i, page in enumerate(doc):
        if i % 20 == 0:
            report(progress, i * 100 / doc.page_count, f"Page {i + 1}")
        w, h = page.rect.width, page.rect.height
        margin = 28
        top = margin - 6 if vertical == "top" else h - margin - size
        box = pymupdf.Rect(margin, top, w - margin, top + size * 2)
        box = box * page.derotation_matrix
        page.insert_textbox(box, pattern.format(n=start + i, total=total), fontsize=size,
                            fontname="helv", color=(0.25, 0.25, 0.28), align=align, rotate=page.rotation)
    return save(doc, out)


# ---------------------------------------------------------------- images

def pdf_to_images(file: str, out_dir: str, fmt: str = "png", dpi: int = 150, progress=None,
                  pages: list[int] | None = None) -> list[str]:
    doc = open_pdf(file)
    numbers = pages if pages else list(range(doc.page_count))
    if len(numbers) == 1:   # one page: no folder needed
        page = doc[numbers[0]]
        report(progress, 30, f"Page {numbers[0] + 1}")
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        target = unique_path(Path(out_dir) / f"{Path(file).stem}_page{numbers[0] + 1}.{fmt}")
        pix.save(str(target), **({"jpg_quality": 90} if fmt == "jpg" else {}))
        return [str(target)]
    folder = Path(unique_path(Path(out_dir) / f"{Path(file).stem}_images"))
    folder.mkdir(parents=True, exist_ok=True)
    outs = []
    for n, i in enumerate(numbers):
        page = doc[i]
        report(progress, n * 100 / len(numbers), f"Page {i + 1} of {doc.page_count}")
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        target = folder / f"page_{i + 1:03d}.{fmt}"
        if fmt == "jpg":
            pix.save(str(target), jpg_quality=90)
        else:
            pix.save(str(target))
        outs.append(str(target))
    return outs


PAGE_SIZES = {"a4": (595, 842), "letter": (612, 792)}
MARGINS = {"none": 0, "small": 24, "large": 56}


def images_to_pdf(files: list[str], out: str, page_size: str = "fit", margin: str = "none", progress=None) -> str:
    doc = pymupdf.open()
    m = MARGINS.get(margin, 0)
    for i, f in enumerate(files):
        report(progress, i * 100 / len(files), f"Adding {Path(f).name}")
        img = pymupdf.open(f)
        iw, ih = img[0].rect.width, img[0].rect.height
        img.close()
        if page_size in PAGE_SIZES:
            pw, ph = PAGE_SIZES[page_size]
            if iw > ih:
                pw, ph = ph, pw
        else:
            pw, ph = iw + 2 * m, ih + 2 * m
        page = doc.new_page(width=pw, height=ph)
        page.insert_image(pymupdf.Rect(m, m, pw - m, ph - m), filename=f, keep_proportion=True)
    report(progress, 95, "Saving")
    return save(doc, out)
