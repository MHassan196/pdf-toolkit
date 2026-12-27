"""OCR using the Tesseract engine built into PyMuPDF (no separate program needed).

Searchable PDF output keeps the original pages untouched and adds an invisible
text layer on top, so quality and file size stay the same.
"""
from __future__ import annotations

import shutil
import urllib.request
from pathlib import Path

import pymupdf

from . import report
from .pdfops import PdfError, open_pdf, save
from ..paths import app_dir, data_dir, unique_path

LANG_NAMES = {
    "eng": "English", "urd": "Urdu", "ara": "Arabic", "hin": "Hindi", "fas": "Persian",
    "ben": "Bengali", "pan": "Punjabi", "fra": "French", "deu": "German", "spa": "Spanish",
    "ita": "Italian", "por": "Portuguese", "rus": "Russian", "tur": "Turkish", "chi_sim": "Chinese (Simplified)",
    "chi_tra": "Chinese (Traditional)", "jpn": "Japanese", "kor": "Korean", "nld": "Dutch", "ind": "Indonesian",
    "msa": "Malay", "tha": "Thai", "vie": "Vietnamese", "pol": "Polish", "ukr": "Ukrainian", "swe": "Swedish",
}
DOWNLOAD_URL = "https://github.com/tesseract-ocr/tessdata_fast/raw/main/{code}.traineddata"
WINDOWS_FONT = Path(r"C:\Windows\Fonts\arial.ttf")  # covers Latin, Arabic/Urdu, Cyrillic, Greek


def tessdata_dir() -> Path:
    """Writable language folder, seeded with the English data shipped with the app."""
    d = data_dir() / "tessdata"
    d.mkdir(parents=True, exist_ok=True)
    bundled = app_dir() / "assets" / "tessdata"
    if bundled.is_dir():
        for f in bundled.glob("*.traineddata"):
            if not (d / f.name).exists():
                shutil.copy2(f, d / f.name)
    return d


def installed_languages() -> list[str]:
    return sorted(p.stem for p in tessdata_dir().glob("*.traineddata") if p.stem != "osd")


def download_language(code: str, progress=None) -> Path:
    target = tessdata_dir() / f"{code}.traineddata"
    tmp = target.with_suffix(".part")
    name = LANG_NAMES.get(code, code)
    report(progress, 2, f"Downloading {name}")
    req = urllib.request.Request(DOWNLOAD_URL.format(code=code), headers={"User-Agent": "PDF-Toolkit"})
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while chunk := r.read(65536):
            f.write(chunk)
            done += len(chunk)
            if total:
                report(progress, done * 100 / total, f"Downloading {name}")
    tmp.replace(target)
    return target


def _score(words) -> int:
    """How much real-looking text OCR found (used to detect sideways pages)."""
    return sum(1 for w in words if len(w[4]) >= 3 and sum(c.isalpha() for c in w[4]) >= 2)


class _OcrHelper:
    """Keeps the documents behind an OCR text page alive until close()."""

    def __init__(self, *docs):
        self.docs = docs

    def close(self):
        for d in self.docs:
            d.close()


def is_photo(page) -> bool:
    """A camera photo (of paper or a screen) rather than a clean scan or a digital page: the 'paper' is not
    white anywhere near most of the page (uneven light, dark edges, a grey screen). Clean scans and
    digital pages are 80-99% near-white; phone photos are well under a third."""
    pix = page.get_pixmap(dpi=40, colorspace=pymupdf.csGRAY)
    hist = [0] * 256
    for v in pix.samples:
        hist[v] += 1
    n = sum(hist) or 1
    return sum(hist[230:]) / n < 0.35


def _native_dpi(page) -> float | None:
    """Pixels per inch of the largest picture on the page (None when the page has no picture)."""
    try:
        infos = page.get_image_info()
    except Exception:
        return None
    best = None
    for info in infos:
        r = pymupdf.Rect(info["bbox"])
        if r.is_empty or not info.get("width"):
            continue
        if best is None or r.get_area() > best[0]:
            best = (r.get_area(), info["width"] / (r.width / 72))
    return best[1] if best else None


def _deskew_angle(img) -> float:
    """Small rotation (degrees) that makes the text lines horizontal: the angle whose row profile is the
    most uneven (lines of text and gaps between them line up)."""
    from PIL import Image
    small = img.copy()
    small.thumbnail((700, 700))
    small = small.point(lambda v: 255 if v < 128 else 0)      # ink as white on black
    best, best_score = 0.0, -1.0
    for tenth in range(-60, 61, 5):                          # -6 to +6 degrees, half-degree steps
        a = tenth / 10
        rot = small.rotate(a, resample=Image.NEAREST, fillcolor=0)
        rows = rot.resize((1, rot.height), Image.BOX).getdata()
        mean = sum(rows) / len(rows)
        score = sum((r - mean) ** 2 for r in rows)
        if score > best_score:
            best, best_score = a, score
    return best


def clean_photo(pix: pymupdf.Pixmap) -> pymupdf.Pixmap:
    """Make a camera photo look like a clean scan for Tesseract: even out the light (divide out the
    blurred background, which also turns dark edges and screen glow white), stretch the contrast and
    straighten small tilts. Takes and returns a greyscale pixmap of the same size."""
    from PIL import Image, ImageChops, ImageFilter, ImageOps
    w, h = pix.width, pix.height
    img = Image.frombytes("L", (w, h), pix.samples)
    # the background: the paper's brightness around each point, without the letters
    small = img.resize((max(8, w // 16), max(8, h // 16)), Image.BILINEAR)
    bg = small.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(2)).resize((w, h), Image.BILINEAR)
    # ink = how much darker than its background each pixel is; paper becomes white everywhere
    ink = ImageChops.subtract(bg, img)
    clean = ImageOps.invert(ImageOps.autocontrast(ink, cutoff=(0, 0.5)))
    clean = clean.point(lambda v: 255 if v > 235 else v)      # wipe faint noise (screen texture, JPEG blocks)
    clean = clean.filter(ImageFilter.MedianFilter(3))         # and the pixel grid of a photographed screen
    angle = _deskew_angle(clean)
    if abs(angle) >= 0.5:
        clean = clean.rotate(angle, resample=Image.BICUBIC, fillcolor=255)
    return pymupdf.Pixmap(pymupdf.csGRAY, w, h, clean.tobytes(), 0)


def ocr_textpage(page, lang, dpi=450, tdir=None, erase_lines=True):
    """OCR the page as displayed (rotation included).
    Returns (helper, helper_page, textpage): helper_page shows the page (for finding photos and table lines);
    keep the helper open while using the textpage, then call helper.close()."""
    tdir = tdir or tessdata_dir()
    photo = is_photo(page)
    # oversized pages (e.g. made from photos at 1 px = 1 pt) would give a huge image Tesseract can't read:
    # keep the long side at most ~5500 px (A4 at 470 dpi)
    longest = max(page.rect.width, page.rect.height) / 72
    dpi = max(min(dpi, int(5500 / longest)), 60)
    if photo:
        # a photo has no detail beyond its own pixels: enlarging it more than ~2.5x only blurs the letters
        # and costs memory; at least 200 dpi keeps small print legible
        native = _native_dpi(page)
        if native:
            dpi = max(min(dpi, int(native * 2.5)), min(dpi, 200))
    # a modest colour copy of the displayed page: enough to find photos and table lines
    helper = pymupdf.open()
    hp = helper.new_page(width=page.rect.width, height=page.rect.height)
    # the sharp image Tesseract reads: greyscale, a third of the memory of colour (matters on small PCs)
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    if photo:
        # uneven light and dark edges: clean it up first. Table-line erasing is skipped, because the dark
        # edges of a photo look like hundreds of long lines and erasing them wipes out the text.
        pix = clean_photo(pix)
        erase_lines = False
        hp.insert_image(hp.rect, pixmap=pix)        # what layout analysis sees matches what was read
    else:
        hp.insert_image(hp.rect, pixmap=page.get_pixmap(dpi=min(dpi, 200)))
    if erase_lines:
        # table borders touching letters make Tesseract misread whole rows: paint them out first
        from .layout import find_tables, merge_segs, raster_segments
        found = merge_segs(raster_segments(hp, 200))
        # only real lines: table grids and long thin rules, never the stems of big letters
        _, loose = find_tables(found, [])
        loose_ids = {id(s) for s in loose}
        k = dpi / 72
        for sg in found:
            if sg.width > 2.5 or (id(sg) in loose_ids and not (sg.o == "h" and sg.b - sg.a >= 60)):
                continue
            half = (max(sg.width, 0.6) + 1.0) / 2
            if sg.o == "h":
                r = (sg.a - 1, sg.pos - half, sg.b + 1, sg.pos + half)
            else:
                r = (sg.pos - half, sg.a - 1, sg.pos + half, sg.b + 1)
            box = pymupdf.IRect(int(r[0] * k), int(r[1] * k), int(r[2] * k) + 1, int(r[3] * k) + 1) & pix.irect
            if not box.is_empty:
                pix.set_rect(box, (255,))
    # MuPDF's OCR returns nothing for greyscale images: hand it a colour copy, freeing the grey one first
    rgb = pymupdf.Pixmap(pymupdf.csRGB, pix)
    del pix
    ocr_pdf = pymupdf.open("pdf", rgb.pdfocr_tobytes(language=lang, tessdata=str(tdir)))
    del rgb
    ocr_page = ocr_pdf[0]
    unzoom = page.rect.width / ocr_page.rect.width
    tp = ocr_page.get_textpage(flags=3, matrix=pymupdf.Matrix(unzoom, unzoom))
    import weakref
    tp.parent = weakref.proxy(hp)       # read it through the helper page (same displayed coordinates)
    return _OcrHelper(ocr_pdf, helper), hp, tp


def _ocr(page, lang, dpi, tdir, erase=True):
    """OCR the page as it is displayed. Returns (words, text) in displayed coordinates."""
    helper, tp_page, tp = ocr_textpage(page, lang, dpi, tdir, erase)
    words = tp_page.get_text("words", textpage=tp)
    text = tp_page.get_text("text", textpage=tp)
    helper.close()
    return words, text


def check_languages(langs: list[str]) -> str:
    tdir = tessdata_dir()
    langs = langs or ["eng"]
    missing = [l for l in langs if not (tdir / f"{l}.traineddata").exists()]
    if missing:
        raise PdfError("Language data missing: " + ", ".join(LANG_NAMES.get(m, m) for m in missing))
    return "+".join(langs)


def _straighten(page, lang, tdir) -> int:
    """If a page reads badly, try the other three orientations and keep the best. Returns degrees turned."""
    base = _score(_ocr(page, lang, 120, tdir, False)[0])
    if base >= 15:
        return 0
    start = page.rotation
    best, best_turn = base, 0
    for turn in (90, 180, 270):
        page.set_rotation((start + turn) % 360)
        s = _score(_ocr(page, lang, 120, tdir, False)[0])
        if s > best * 1.5 + 3:
            best, best_turn = s, turn
    page.set_rotation((start + best_turn) % 360)
    return best_turn


def _add_text_layer(page, words, font):
    """Write each recognised word invisibly over the place it appears on the page.
    Words are in displayed coordinates; the derotation morph maps them onto the stored page."""
    tw = pymupdf.TextWriter(page.rect)
    for x0, y0, x1, y1, text, *_ in words:
        r = pymupdf.Rect(x0, y0, x1, y1)
        if r.is_empty or not text.strip():
            continue
        try:
            unit = font.text_length(text, fontsize=1)
        except Exception:
            continue
        size = min(r.width / unit if unit else r.height, r.height * 1.1)
        if size < 1:
            continue
        try:
            tw.append(pymupdf.Point(r.x0, r.y1 - r.height * 0.2), text, font=font, fontsize=size)
        except Exception:
            continue  # a character the font can't show: skip that word, keep the rest
    if not page.rotation:
        tw.write_text(page, render_mode=3)  # 3 = invisible text
        return
    # rotated page: write upright on a helper page, then place it turned to match the page
    tmp = pymupdf.open()
    tp = tmp.new_page(width=page.rect.width, height=page.rect.height)
    tw.write_text(tp, render_mode=3)
    page.show_pdf_page(page.rect * page.derotation_matrix, tmp, 0, rotate=page.rotation)
    tmp.close()


def run_ocr(files: list[str], out_dir_for, langs: list[str], output: str, fix_rotation: bool = True,
            dpi: int = 450, skip_text_pages: bool = True, progress=None) -> list[tuple[str, str]]:
    """output: 'pdf' (searchable PDF), 'docx' or 'txt'. Returns [(path, note)]."""
    tdir = tessdata_dir()
    langs = langs or ["eng"]
    missing = [l for l in langs if not (tdir / f"{l}.traineddata").exists()]
    if missing:
        raise PdfError("Language data missing: " + ", ".join(LANG_NAMES.get(m, m) for m in missing))
    lang = "+".join(langs)
    font = pymupdf.Font(fontfile=str(WINDOWS_FONT)) if WINDOWS_FONT.exists() else pymupdf.Font("helv")

    if output == "docx":
        # Word output uses the layout engine, so tables, columns and positions are kept
        from .convert import pdf_to_word
        outs = []
        for i, f in enumerate(files):
            def sub(p, msg="", i=i):
                report(progress, (i + p / 100) * 100 / len(files), msg)
            outs.append(pdf_to_word(f, str(Path(out_dir_for(f)) / f"{Path(f).stem}_ocr.docx"), sub,
                                    langs=langs, force_ocr="missing" if skip_text_pages else True,
                                    fix_rotation=fix_rotation))
        return outs

    docs = [(f, open_pdf(f)) for f in files]
    total = sum(d.page_count for _, d in docs) or 1
    done = 0
    outs = []
    for file, doc in docs:
        stem = Path(file).stem
        texts, turned, skipped = [], 0, 0
        for page in doc:
            report(progress, done * 100 / total, f"Reading page {page.number + 1} of {doc.page_count} · {Path(file).name}")
            done += 1
            existing = page.get_text("text").strip()
            if skip_text_pages and len(existing) > 50:
                skipped += 1
                texts.append(existing)
                continue
            if fix_rotation and _straighten(page, lang, tdir):
                turned += 1
            words, text = _ocr(page, lang, dpi, tdir)
            if output == "pdf":
                _add_text_layer(page, words, font)
            else:
                texts.append(text)
        notes = []
        if turned:
            notes.append(f"{turned} page{'s' if turned > 1 else ''} turned upright")
        if skipped:
            notes.append(f"{skipped} page{'s' if skipped > 1 else ''} already had text")
        note = ", ".join(notes)
        folder = Path(out_dir_for(file))
        if output == "pdf":
            doc.subset_fonts()
            outs.append((save(doc, str(folder / f"{stem}_ocr.pdf"), garbage=4), note))
        else:
            target = unique_path(folder / f"{stem}_ocr.txt")
            Path(target).write_text("\n\n\f".join(texts), encoding="utf-8")
            outs.append((target, note))
    return outs
