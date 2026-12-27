"""Every tool the app offers: what it accepts, its options and the engine call it makes."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .. import settings
from ..core import IMAGE_EXT, OFFICE_EXT, PDF_EXT, convert, ocr, pdfops
from ..paths import find_soffice

CATEGORIES = ["Convert", "Organize", "Edit & sign", "Watermark", "Security", "OCR"]
CATEGORY_TITLES = {"Convert": "Convert", "Organize": "Organize", "Edit & sign": "Edit & sign",
                   "Watermark": "Watermark", "Security": "Protect", "OCR": "Recognise text"}


@dataclass
class Option:
    key: str
    label: str
    kind: str = "text"          # text | password | choice | toggle | int | langs
    default: object = None
    choices: list[tuple] = field(default_factory=list)   # (value, label) or (value, label, explanation)
    help: str = ""
    visible_if: tuple[str, str] | None = None
    minimum: int = 0
    maximum: int = 9999
    placeholder: str = ""


@dataclass
class RunContext:
    out_dir_for: Callable[[str], str]
    output_name: str = ""


@dataclass
class Tool:
    key: str
    name: str
    desc: str
    category: str
    icon: str
    accepts: set[str]
    multi: bool = True
    ordered: bool = False
    single_output: str = ""     # default file name when every input goes into one file
    options: list[Option] = field(default_factory=list)
    run: Callable | None = None  # run(files, opts, ctx, progress) -> list[(path, note)]
    button: str = "Run"
    done_title: str = "Done"
    footer: str = ""
    page: str = "generic"       # generic | editor | watermark
    hint: str = ""
    pages: str = "view"         # how the page preview behaves: view | select | split | organize | none
    cards: bool = False         # show the files as reorderable cards (merge, images) instead of a page preview


def _each(files, fn, progress):
    """Run fn(file, sub_progress) for every file and gather its outputs."""
    outs = []
    for i, f in enumerate(files):
        def sub(p, msg="", i=i):
            if progress:
                progress(int((i + p / 100) * 100 / len(files)), msg)
        r = fn(f, sub)
        outs.extend(r if isinstance(r, list) else [r])
    return outs


def _out(ctx, f, suffix, ext):
    return str(Path(ctx.out_dir_for(f)) / f"{Path(f).stem}{suffix}{ext}")


# ------------------------------------------------------------------ run functions
# opts may carry choices made in the page preview:
#   _pages: {file: [0-based pages] or None for all}   _order: [(page, extra rotation)]

def _pages(o, f):
    return (o.get("_pages") or {}).get(f)


def run_pdf2word(files, o, ctx, progress):
    return _each(files, lambda f, p: [convert.pdf_to_word(f, _out(ctx, f, "", ".docx"), p, pages=_pages(o, f) or "",
                                                          langs=o.get("langs"))], progress)


def run_word2pdf(files, o, ctx, progress):
    so = find_soffice(settings.get("soffice_path") or None)
    return _each(files, lambda f, p: [(convert.office_to_pdf(f, ctx.out_dir_for(f), so, p), "")], progress)


def run_pdf2img(files, o, ctx, progress):
    def one(f, p):
        imgs = pdfops.pdf_to_images(f, ctx.out_dir_for(f), o["format"], int(o["dpi"]), p, pages=_pages(o, f))
        if len(imgs) == 1:
            return [(imgs[0], "1 image")]
        return [(str(Path(imgs[0]).parent), f"{len(imgs)} images")] if imgs else []
    return _each(files, one, progress)


def run_img2pdf(files, o, ctx, progress):
    out = str(Path(ctx.out_dir_for(files[0])) / ctx.output_name)
    return [(pdfops.images_to_pdf(files, out, o["size"], o["margin"], progress), f"{len(files)} pages")]


def run_merge(files, o, ctx, progress):
    out = str(Path(ctx.out_dir_for(files[0])) / ctx.output_name)
    path = pdfops.merge(files, out, o["bookmarks"], progress, pages=o.get("_pages"))
    n = pdfops.page_count(path)
    return [(path, f"{len(files)} files · {n} pages")]


def run_split(files, o, ctx, progress):
    f = files[0]
    outs = pdfops.split(f, ctx.out_dir_for(f), o["mode"], o.get("ranges", ""), o.get("chunk", 1), progress,
                        selected=_pages(o, f), separate=o.get("separate", False))
    return [(p, f"{pdfops.page_count(p)} page{'s' if pdfops.page_count(p) != 1 else ''}") for p in outs]


def run_compress(files, o, ctx, progress):
    from ..settings import human_size

    def one(f, p):
        out, before, after = pdfops.compress(f, _out(ctx, f, "_compressed", ".pdf"), o["level"], p)
        saved = max(0, before - after)
        note = f"{human_size(before)} → {human_size(after)}" + (f" (−{saved * 100 // before}%)" if before else "")
        return [(out, note)]
    return _each(files, one, progress)


def run_organize(files, o, ctx, progress):
    f = files[0]
    order = o.get("_order") or []
    return [(pdfops.rearrange(f, _out(ctx, f, "_organized", ".pdf"), order, progress), f"{len(order)} pages")]


def run_protect(files, o, ctx, progress):
    if o["password"] != o["confirm"]:
        raise pdfops.PdfError("The two passwords don’t match.")
    return _each(files, lambda f, p: [(pdfops.protect(f, _out(ctx, f, "_protected", ".pdf"), o["password"],
                                                      o["print"], o["copy"], p), "Password added")], progress)


def run_unlock(files, o, ctx, progress):
    return _each(files, lambda f, p: [(pdfops.unlock(f, _out(ctx, f, "_unlocked", ".pdf"), o["password"], p),
                                       "Password removed")], progress)


def run_numbers(files, o, ctx, progress):
    return _each(files, lambda f, p: [(pdfops.page_numbers(f, _out(ctx, f, "_numbered", ".pdf"), o["position"],
                                                           o["format"], int(o["start"]), int(o["size"]), p), "")],
                 progress)


def run_ocr(files, o, ctx, progress):
    return ocr.run_ocr(files, ctx.out_dir_for, o["langs"], o["output"], o["fix_rotation"], progress=progress)


# ------------------------------------------------------------------ registry

PDF = PDF_EXT
PDF_IMG = PDF_EXT | IMAGE_EXT

LANGS = Option("langs", "Text language (for scanned pages)", "langs", ["eng"])

TOOLS: list[Tool] = [
    Tool("pdf2word", "PDF to Word", "Editable DOCX that keeps the layout", "Convert", "file-text", PDF,
         run=run_pdf2word, button="Convert to Word", done_title="{n} converted to Word", pages="select",
         options=[LANGS],
         footer="Scanned pages are read with OCR automatically."),
    Tool("word2pdf", "Word to PDF", "DOCX, DOC, ODT, RTF to PDF", "Convert", "file-down", OFFICE_EXT,
         run=run_word2pdf, button="Convert to PDF", done_title="{n} converted to PDF", pages="none",
         hint="Works on its own for .docx files. For .doc, .odt and .rtf, install LibreOffice (free)."),
    Tool("pdf2img", "PDF to Image", "Save pages as JPG or PNG", "Convert", "image", PDF, run=run_pdf2img,
         button="Convert to images", done_title="Images ready", pages="select",
         options=[Option("format", "Image type", "choice", "png", [("png", "PNG"), ("jpg", "JPG")]),
                  Option("dpi", "Quality", "choice", "150", [("96", "Screen"), ("150", "Standard"), ("300", "Print")])]),
    Tool("img2pdf", "Image to PDF", "Turn photos and scans into a PDF", "Convert", "images", IMAGE_EXT,
         ordered=True, cards=True, single_output="Images.pdf", run=run_img2pdf, button="Create PDF",
         done_title="PDF created",
         options=[Option("size", "Page size", "choice", "fit", [("fit", "Fit image"), ("a4", "A4"), ("letter", "Letter")]),
                  Option("margin", "Margin", "choice", "none", [("none", "None"), ("small", "Small"), ("large", "Large")])],
         hint="Drag the pictures to set the page order."),
    Tool("merge", "Merge PDF", "Combine files and pick their pages", "Organize", "layers", PDF_IMG, ordered=True,
         cards=True, single_output="Merged.pdf", run=run_merge, button="Merge {n} files", done_title="Files merged",
         options=[Option("bookmarks", "Add a bookmark for each file", "toggle", True)],
         hint="Drag files to set the order. Double-click a file (or use Choose pages) to pick its pages."),
    Tool("split", "Split PDF", "Separate pages or extract a range", "Organize", "scissors", PDF, multi=False,
         run=run_split, button="Split PDF", done_title="Split into {n}", pages="split",
         options=[Option("mode", "How to split", "choice", "ranges",
                         [("ranges", "Custom ranges", "Choose where each new file starts"),
                          ("select", "Extract pages", "Pick the pages you want to pull out"),
                          ("every", "Every page", "One file for each page"),
                          ("chunks", "Fixed size", "A new file every few pages")]),
                  Option("ranges", "Page ranges", "text", "", visible_if=("mode", "ranges"),
                         placeholder="e.g. 1-3, 4-8, 9-",
                         help="Or click a page in the preview to start a new file there."),
                  Option("separate", "Save each selected page as its own file", "toggle", False,
                         visible_if=("mode", "select")),
                  Option("chunk", "Pages per file", "int", 2, visible_if=("mode", "chunks"), minimum=1)]),
    Tool("organize", "Organize pages", "Reorder, rotate and delete pages", "Organize", "rotate", PDF, multi=False,
         run=run_organize, button="Save changes", done_title="Pages updated", pages="organize",
         hint="Drag pages to reorder. Select pages, then rotate or remove them. Nothing changes until you save."),
    Tool("compress", "Compress PDF", "Make files smaller to share", "Organize", "compress", PDF, run=run_compress,
         button="Compress", done_title="{n} compressed",
         options=[Option("level", "Compression", "choice", "balanced",
                         [("light", "Light"), ("balanced", "Balanced"), ("strong", "Strong")],
                         help="Strong makes the smallest files but pictures lose some sharpness.")]),
    Tool("edit", "Edit PDF", "Change text, add images and shapes", "Edit & sign", "edit", PDF, multi=False,
         page="editor"),
    Tool("sign", "Sign PDF", "Draw, type or upload a signature", "Edit & sign", "sign", PDF, multi=False,
         page="editor"),
    Tool("numbers", "Page numbers", "Number every page", "Edit & sign", "hash", PDF, run=run_numbers,
         button="Add page numbers", done_title="Page numbers added",
         options=[Option("position", "Position", "choice", "bottom-center",
                         [("bottom-center", "Bottom centre"), ("bottom-right", "Bottom right"),
                          ("bottom-left", "Bottom left"), ("top-center", "Top centre"), ("top-right", "Top right")]),
                  Option("format", "Style", "choice", "n", [("n", "1"), ("page_n", "Page 1"),
                                                           ("page_n_of", "Page 1 of 9"), ("n_slash", "1 / 9")]),
                  Option("start", "First number", "int", 1, minimum=0),
                  Option("size", "Font size", "int", 10, minimum=6, maximum=36)]),
    Tool("wm_add", "Add watermark", "Stamp text or a logo", "Watermark", "drop", PDF, multi=False,
         page="watermark"),
    Tool("wm_remove", "Remove watermark", "Take off watermark layers", "Watermark", "drop-off", PDF, multi=False,
         page="watermark"),
    Tool("ocr", "OCR", "Make scans searchable and copyable", "OCR", "scan", PDF_IMG, run=run_ocr,
         button="Start OCR", done_title="Text recognised in {n}",
         options=[Option("langs", "Document languages", "langs", ["eng"]),
                  Option("output", "Save as", "choice", "pdf", [("pdf", "Searchable PDF"), ("docx", "Word"),
                                                                ("txt", "Text")]),
                  Option("fix_rotation", "Fix sideways pages", "toggle", True)],
         footer="OCR works best on clear scans. Check names and numbers before relying on them."),
    Tool("protect", "Protect PDF", "Lock with a password", "Security", "lock", PDF, run=run_protect,
         button="Protect", done_title="{n} protected",
         options=[Option("password", "Password", "password", ""),
                  Option("confirm", "Repeat password", "password", ""),
                  Option("print", "Allow printing", "toggle", True),
                  Option("copy", "Allow copying text", "toggle", False)],
         footer="Keep the password safe: there is no way to recover it."),
    Tool("unlock", "Unlock PDF", "Remove a password you know", "Security", "unlock", PDF, run=run_unlock,
         button="Unlock", done_title="{n} unlocked",
         options=[Option("password", "Password", "password", "",
                         help="Leave empty if the file opens without one but blocks printing or copying.")],
         hint="Only unlock files you own or have permission to change."),
]

BY_KEY = {t.key: t for t in TOOLS}


def tools_for_file(path: str) -> list[Tool]:
    ext = Path(path).suffix.lower()
    return [t for t in TOOLS if ext in t.accepts]
