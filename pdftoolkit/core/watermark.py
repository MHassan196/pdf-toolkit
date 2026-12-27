"""Add and remove watermarks.

Watermarks added here are wrapped in ``/Artifact <</Subtype /Watermark>> BDC ... EMC``
(the same marking Adobe Acrobat uses), so they can later be removed cleanly
without touching the real page content.
"""
from __future__ import annotations

import io
import re

import pymupdf
from PIL import Image

POSITIONS = {  # (x, y) as fractions of the page
    "top-left": (0.2, 0.15), "top-center": (0.5, 0.15), "top-right": (0.8, 0.15),
    "middle-left": (0.2, 0.5), "center": (0.5, 0.5), "middle-right": (0.8, 0.5),
    "bottom-left": (0.2, 0.85), "bottom-center": (0.5, 0.85), "bottom-right": (0.8, 0.85),
}

MARK_START = b"/Artifact <</Type /Pagination /Subtype /Watermark>> BDC\n"
MARK_END = b"\nEMC\n"


def _hex_to_rgb(color: str):
    c = color.lstrip("#")
    return tuple(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _prepare(page):
    """Make sure existing content is wrapped in q/Q so our stream is self-contained."""
    if not getattr(page, "is_wrapped", True):
        page.wrap_contents()
    return set(page.get_contents())


def _mark_new_streams(page, before: set):
    doc = page.parent
    for xref in page.get_contents():
        if xref not in before:
            data = doc.xref_stream(xref)
            doc.update_stream(xref, MARK_START + data + MARK_END)


def _anchor(page, position):
    """position: a name from POSITIONS, or (fx, fy) fractions of the page (from dragging in the preview)."""
    if isinstance(position, (tuple, list)) and len(position) == 2:
        fx, fy = (min(1.0, max(0.0, float(v))) for v in position)
    else:
        fx, fy = POSITIONS.get(position, POSITIONS["center"])
    r = page.rect  # visible (rotated) page area
    return pymupdf.Point(r.x0 + r.width * fx, r.y0 + r.height * fy)


def apply_text(doc: pymupdf.Document, text: str, size: float = 48, opacity: float = 0.25,
               angle: float = -45, color: str = "#D13B34", position: str = "center",
               pages: list[int] | None = None, bold: bool = True):
    if not text.strip():
        return
    font = pymupdf.Font("helv" if not bold else "hebo")
    rgb = _hex_to_rgb(color)
    for pno in pages if pages is not None else range(doc.page_count):
        page = doc[pno]
        before = _prepare(page)
        center = _anchor(page, position) * page.derotation_matrix
        width = font.text_length(text, fontsize=size)
        start = pymupdf.Point(center.x - width / 2, center.y + size * 0.35)
        tw = pymupdf.TextWriter(page.rect)
        tw.append(start, text, font=font, fontsize=size)
        # rotate around the text centre; add the page rotation so it looks right on rotated pages
        mat = pymupdf.Matrix(angle + page.rotation)
        tw.write_text(page, color=rgb, opacity=opacity, morph=(center, mat), overlay=True)
        _mark_new_streams(page, before)


def _image_bytes(path: str, opacity: float, angle: float) -> tuple[bytes, float, float]:
    img = Image.open(path).convert("RGBA")
    if angle:
        img = img.rotate(-angle, expand=True, resample=Image.BICUBIC)
    alpha = img.getchannel("A").point(lambda a: int(a * opacity))
    img.putalpha(alpha)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue(), img.width, img.height


def apply_image(doc: pymupdf.Document, image_path: str, scale: float = 0.4, opacity: float = 0.3,
                angle: float = 0, position: str = "center", pages: list[int] | None = None):
    data, iw, ih = _image_bytes(image_path, opacity, angle)
    for pno in pages if pages is not None else range(doc.page_count):
        page = doc[pno]
        before = _prepare(page)
        c = _anchor(page, position)
        w = page.rect.width * scale
        h = w * ih / iw
        rect = pymupdf.Rect(c.x - w / 2, c.y - h / 2, c.x + w / 2, c.y + h / 2) * page.derotation_matrix
        page.insert_image(rect, stream=data, overlay=True, rotate=0)
        _mark_new_streams(page, before)


# ------------------------------------------------------------------ removal

_ARTIFACT_RE = re.compile(rb"/Artifact\s*<<[^>]*?/Watermark[^>]*?>>\s*BDC.*?EMC", re.S)


def _strip_blocks(doc, page, pattern) -> int:
    removed = 0
    for xref in page.get_contents():
        data = doc.xref_stream(xref)
        new, n = pattern.subn(b"", data)
        if n:
            doc.update_stream(xref, new)
            removed += n
    return removed


def _watermark_layer_names(doc, page) -> list[bytes]:
    """Resource names (e.g. /MC0) on this page that point to a layer called *watermark*."""
    try:
        ocgs = doc.get_ocgs() or {}
    except Exception:
        return []
    wm_xrefs = {x for x, info in ocgs.items() if "watermark" in str(info.get("name", "")).lower()}
    if not wm_xrefs:
        return []
    kind, value = doc.xref_get_key(page.xref, "Resources/Properties")
    if kind == "xref":
        value = doc.xref_object(int(value.split()[0]))
    names = []
    for name, xref in re.findall(r"/([^\s/<>\[\]]+)\s+(\d+)\s+0\s+R", value or ""):
        if int(xref) in wm_xrefs:
            names.append(name.encode())
    return names


def remove(doc: pymupdf.Document, text: str = "", remove_annotations: bool = True,
           remove_stamps: bool = False, progress=None) -> dict:
    """Remove watermarks. Returns counts of what was removed."""
    counts = {"marked": 0, "layers": 0, "annotations": 0, "text": 0}
    for pno, page in enumerate(doc):
        if progress and pno % 10 == 0:
            progress(int(pno * 100 / max(1, doc.page_count)), f"Page {pno + 1}")
        counts["marked"] += _strip_blocks(doc, page, _ARTIFACT_RE)
        for name in _watermark_layer_names(doc, page):
            pat = re.compile(rb"/OC\s*/" + re.escape(name) + rb"\s*BDC.*?EMC", re.S)
            counts["layers"] += _strip_blocks(doc, page, pat)
        if remove_annotations:
            kinds = {"Watermark"} | ({"Stamp"} if remove_stamps else set())
            for annot in list(page.annots() or []):
                if annot.type[1] in kinds:
                    page.delete_annot(annot)
                    counts["annotations"] += 1
        if text.strip():
            quads = page.search_for(text.strip(), quads=True)
            for q in quads:
                try:
                    page.add_redact_annot(q, fill=False)
                except TypeError:
                    page.add_redact_annot(q)
            if quads:
                kw = {"images": pymupdf.PDF_REDACT_IMAGE_NONE}
                if hasattr(pymupdf, "PDF_REDACT_LINE_ART_NONE"):
                    kw["graphics"] = pymupdf.PDF_REDACT_LINE_ART_NONE
                page.apply_redactions(**kw)
                counts["text"] += len(quads)
    return counts
