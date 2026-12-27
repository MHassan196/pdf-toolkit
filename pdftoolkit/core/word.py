"""Write analysed PDF pages (see layout.py) into a .docx that keeps the original layout.

Page structure is rebuilt as Word content rather than floating boxes, so the result stays editable:
rows of the page follow each other as paragraphs, side-by-side columns become borderless tables,
ruled grids become real tables, aligned columns of text use tab stops, and letter spacing is tuned
so every line keeps its original width even when the original font isn't installed.
"""
from __future__ import annotations

import io
import math
import os
import re
import statistics
from functools import lru_cache
from pathlib import Path

import pymupdf
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ROW_HEIGHT_RULE, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_UNDERLINE, WD_ALIGN_PARAGRAPH, WD_LINE_SPACING, WD_TAB_ALIGNMENT
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from .layout import Image, Line, PageLayout, Rule, Table

ASC = 0.80          # where Word puts the baseline inside an exact-height line (fraction from the top)
PAD = 0.3           # left/right padding inside table cells (pt)
TINY = 0.15         # height of the spacer paragraphs Word needs around tables (pt)
# Google Docs won't draw an empty paragraph shorter than ~2.6pt. Spacers and rule lines give most of
# that back from their space-before, so pages don't grow there (Word ends up a hair tighter instead).
GDOCS_GIVE = 2.0
TWIP = 20
SERIF_HINTS = ("times", "serif", "georgia", "garamond", "cambria", "bookman", "roman", "minion", "palatino",
               "baskerville", "caslon", "didot", "bodoni", "merriweather", "playfair", "lora", "crimson",
               "charter", "century", "constantia", "bookantiqua", "goudy", "sabon", "utopia", "cmr", "nimbusrom")


# ---------------------------------------------------------------- fonts

@lru_cache(maxsize=1)
def installed_fonts() -> dict[str, dict[str, str]]:
    """family (lower, no spaces) -> {'name': display name, 'r'/'b'/'i'/'bi': file path}"""
    fonts: dict[str, dict[str, str]] = {}
    try:
        import winreg
    except ImportError:
        return fonts
    windir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts"
    for root, base in ((winreg.HKEY_LOCAL_MACHINE, windir), (winreg.HKEY_CURRENT_USER, local)):
        try:
            key = winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts")
        except OSError:
            continue
        i = 0
        while True:
            try:
                name, value, _ = winreg.EnumValue(key, i)
            except OSError:
                break
            i += 1
            path = Path(value) if os.path.isabs(value) else base / value
            name = re.sub(r"\s*\((TrueType|OpenType|All res)\)\s*$", "", name)
            for part in name.split(" & "):
                style = "r"
                fam = part
                m = re.search(r"\s(Bold Italic|Bold Oblique|Bold|Italic|Oblique)$", part)
                if m:
                    fam = part[: m.start()]
                    style = {"Bold Italic": "bi", "Bold Oblique": "bi", "Bold": "b"}.get(m.group(1), "i")
                k = fam.lower().replace(" ", "")
                fonts.setdefault(k, {"name": fam})[style] = str(path)
    return fonts


def _family_key(pdf_font: str) -> str:
    base = pdf_font.split("+", 1)[-1]
    fam = re.split(r"[-,]", base, 1)[0]
    fam = re.sub(r"(PSMT|PS|MT|Std|Pro|LT)$", "", fam)
    fam = re.sub(r"(Bold|Italic|Oblique|Regular|Roman|Medium|Light|Semibold|SemiBold|Black)+$", "", fam)
    return fam.lower().replace(" ", "")


def choose_font(pdf_font: str, flags: int, avg_char_w: float, size: float) -> str:
    """The Word font to use: the original if installed, else the closest common font."""
    fonts = installed_fonts()
    key = _family_key(pdf_font)
    if key in fonts:
        return fonts[key]["name"]
    for k, v in fonts.items():          # e.g. "timesnewroman" vs "timesnewromanps"
        if key and len(key) > 4 and (k.startswith(key) or key.startswith(k)) and abs(len(k) - len(key)) <= 3:
            return v["name"]
    low = pdf_font.lower()
    if any(x in low for x in ("courier", "mono", "consol", "code")):
        return "Courier New"
    if any(x in low for x in SERIF_HINTS) and "sans" not in low:
        return "Times New Roman"
    # the 'serif' flag is often wrong in PDFs: trust it only for fonts without a real name
    named = bool(re.search(r"[A-Za-z]{4,}", low.split("+", 1)[-1])) and "type3" not in low
    if flags & 4 and not named:
        return "Times New Roman"
    # wide geometric sans (Poppins, Montserrat…) read closer to Verdana than Arial
    if size and avg_char_w / size > 0.56:
        return "Verdana"
    return "Arial"


@lru_cache(maxsize=64)
def _measure_font(name: str, bold: bool, italic: bool):
    fam = installed_fonts().get(name.lower().replace(" ", ""), {})
    style = ("bi" if bold and italic else "b" if bold else "i" if italic else "r")
    path = fam.get(style) or fam.get("r")
    try:
        if path and not path.lower().endswith((".fon", ".ttc")):
            return pymupdf.Font(fontfile=path)
        if path and path.lower().endswith(".ttc"):
            return pymupdf.Font(fontfile=path, fontbuffer=None)
    except Exception:
        pass
    return pymupdf.Font("hebo" if bold else "helv")


def text_width(text: str, name: str, bold: bool, italic: bool, size: float) -> float:
    try:
        return _measure_font(name, bold, italic).text_length(text, fontsize=size)
    except Exception:
        return len(text) * size * 0.5


# ---------------------------------------------------------------- schema order
# Word forgives properties in any order; Google Docs and others silently drop the ones out of place
# (a table's fixed widths and cell padding among them). Everything is put in the order the standard sets.
_ORDER = {
    "pPr": "pStyle keepNext keepLines pageBreakBefore framePr widowControl numPr suppressLineNumbers pBdr shd "
           "tabs suppressAutoHyphens kinsoku wordWrap overflowPunct topLinePunct autoSpaceDE autoSpaceDN bidi "
           "adjustRightInd snapToGrid spacing ind contextualSpacing mirrorIndents suppressOverlap jc "
           "textDirection textAlignment textboxTightWrap outlineLvl divId cnfStyle rPr sectPr pPrChange",
    "rPr": "rStyle rFonts b bCs i iCs caps smallCaps strike dstrike outline shadow emboss imprint noProof "
           "snapToGrid vanish webHidden color spacing w kern position sz szCs highlight u effect bdr shd fitText "
           "vertAlign rtl cs em lang eastAsianLayout specVanish oMath",
    "tblPr": "tblStyle tblpPr tblOverlap bidiVisual tblStyleRowBandSize tblStyleColBandSize tblW jc tblCellSpacing "
             "tblInd tblBorders shd tblLayout tblCellMar tblLook tblCaption tblDescription",
    "tcPr": "cnfStyle tcW gridSpan hMerge vMerge tcBorders shd noWrap tcMar textDirection tcFitText vAlign hideMark",
    "trPr": "cnfStyle divId gridBefore gridAfter wBefore wAfter cantSplit trHeight tblHeader tblCellSpacing jc hidden",
}
_RANK = {k: {n: i for i, n in enumerate(v.split())} for k, v in _ORDER.items()}


def _tidy_sizes(root):
    """Runs without a size (tabs, mostly) would use the 11pt default. Word clips them to an exact line
    height; Google Docs grows the line to fit them, so small text gets big gaps. Give them their
    neighbour's size, and the paragraph mark the paragraph's smallest."""
    W_SZ, W_RPR = qn("w:sz"), qn("w:rPr")

    def size_of(r):
        rpr = r.find(W_RPR)
        sz = rpr.find(W_SZ) if rpr is not None else None
        return sz.get(qn("w:val")) if sz is not None else None

    def set_size(holder, val):
        rpr = holder.find(W_RPR)
        if rpr is None:
            rpr = _el("w:rPr")
            holder.insert(0, rpr) if holder.tag == qn("w:r") else holder.append(rpr)
        if rpr.find(W_SZ) is None:
            rpr.append(_el("w:sz", **{"w:val": val}))
            rpr.append(_el("w:szCs", **{"w:val": val}))

    for para in root.iter(qn("w:p")):
        runs = [r for r in para.iter(qn("w:r"))]
        sizes = [size_of(r) for r in runs]
        known = [v for v in sizes if v]
        if not known:
            continue
        for i, r in enumerate(runs):
            if sizes[i]:
                continue
            prev = next((sizes[j] for j in range(i - 1, -1, -1) if sizes[j]), None)
            nxt = next((sizes[j] for j in range(i + 1, len(runs)) if sizes[j]), None)
            set_size(r, prev or nxt)
        ppr = para.find(qn("w:pPr"))
        if ppr is None:
            ppr = _el("w:pPr")
            para.insert(0, ppr)
        set_size(ppr, min(known, key=lambda v: int(v)))


def _normalise(root):
    for kind, rank in _RANK.items():
        for el in root.iter(qn(f"w:{kind}")):
            kids = list(el)
            seen = {}
            for k in kids:                       # duplicates: the last one written wins
                seen[k.tag] = k
            keep = [k for k in kids if seen.get(k.tag) is k]
            keep.sort(key=lambda k: rank.get(k.tag.split("}")[-1], 999))
            for k in kids:
                el.remove(k)
            for k in keep:
                el.append(k)


# ---------------------------------------------------------------- low-level docx helpers

def _el(tag, **attrs):
    e = OxmlElement(tag)
    for k, v in attrs.items():
        e.set(qn(k), str(v))
    return e


def _ppr(p):
    return p._p.get_or_add_pPr()


def para_shading(p, fill: str):
    _ppr(p).append(_el("w:shd", **{"w:val": "clear", "w:color": "auto", "w:fill": fill}))


def para_borders(p, sides: dict):
    """sides: name -> (size_eighths, color, space_pt)"""
    bdr = _el("w:pBdr")
    for side in ("top", "left", "bottom", "right"):
        if side in sides:
            sz, color, space = sides[side]
            bdr.append(_el(f"w:{side}", **{"w:val": "single", "w:sz": max(2, int(sz)), "w:space": int(space),
                                           "w:color": color}))
    _ppr(p).append(bdr)


def run_spacing(run, pts: float):
    tw = math.floor(pts * TWIP)     # round down: a line must never come out wider
    if tw:
        run._r.get_or_add_rPr().append(_el("w:spacing", **{"w:val": tw}))


def add_hyperlink(p, url: str):
    rid = p.part.relate_to(url, RT.HYPERLINK, is_external=True)
    h = _el("w:hyperlink", **{"r:id": rid})
    p._p.append(h)
    return h


def cell_margins(cell_or_table, top=0.0, left=0.0, bottom=0.0, right=0.0, table=False):
    tag = "w:tblCellMar" if table else "w:tcMar"
    pr = cell_or_table._tbl.tblPr if table else cell_or_table._tc.get_or_add_tcPr()
    mar = _el(tag)
    for side, v in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        mar.append(_el(f"w:{side}", **{"w:w": int(round(v * TWIP)), "w:type": "dxa"}))
    pr.append(mar)


def table_borders(table, val="none"):
    b = _el("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        b.append(_el(f"w:{side}", **{"w:val": val, "w:sz": 0, "w:space": 0, "w:color": "auto"}))
    table._tbl.tblPr.append(b)


def table_fixed(table, widths_pt: list[float], indent_pt: float = 0):
    tblPr = table._tbl.tblPr
    tblPr.append(_el("w:tblLayout", **{"w:type": "fixed"}))
    tblPr.append(_el("w:tblW", **{"w:w": int(round(sum(widths_pt) * TWIP)), "w:type": "dxa"}))
    if indent_pt:
        tblPr.append(_el("w:tblInd", **{"w:w": int(round(indent_pt * TWIP)), "w:type": "dxa"}))
    grid = table._tbl.tblGrid
    for gc, w in zip(grid.findall(qn("w:gridCol")), widths_pt):
        gc.set(qn("w:w"), str(int(round(w * TWIP))))


def cell_width(cell, w_pt: float):
    tcPr = cell._tc.get_or_add_tcPr()
    for old in tcPr.findall(qn("w:tcW")):
        tcPr.remove(old)
    tcPr.insert(0, _el("w:tcW", **{"w:w": int(round(w_pt * TWIP)), "w:type": "dxa"}))


def cell_borders(cell, borders: dict):
    tcPr = cell._tc.get_or_add_tcPr()
    b = _el("w:tcBorders")
    for side in ("top", "left", "bottom", "right"):
        if side in borders:
            w, color = borders[side]
            b.append(_el(f"w:{side}", **{"w:val": "single", "w:sz": max(2, min(96, int(round(w * 8)))),
                                         "w:space": 0, "w:color": color}))
        else:
            b.append(_el(f"w:{side}", **{"w:val": "nil"}))
    tcPr.append(b)


def cell_fill(cell, fill: str):
    cell._tc.get_or_add_tcPr().append(_el("w:shd", **{"w:val": "clear", "w:color": "auto", "w:fill": fill}))


def cell_valign(cell, val="top"):
    cell._tc.get_or_add_tcPr().append(_el("w:vAlign", **{"w:val": val}))


def row_height(row, h_pt: float, exact=False):
    row.height = Pt(max(h_pt, 1))
    row.height_rule = WD_ROW_HEIGHT_RULE.EXACTLY if exact else WD_ROW_HEIGHT_RULE.AT_LEAST
    trPr = row._tr.get_or_add_trPr()
    trPr.append(_el("w:cantSplit"))


def tiny_paragraph(p):
    """An almost invisible paragraph (Word needs one after a table and in empty cells)."""
    pf = p.paragraph_format
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    pf.line_spacing = Pt(TINY)
    _ppr(p).append(_el("w:rPr"))
    rpr = _ppr(p).find(qn("w:rPr"))
    rpr.append(_el("w:sz", **{"w:val": 2}))
    rpr.append(_el("w:szCs", **{"w:val": 2}))
    return p


def slack(gap: float) -> float:
    """Big empty gaps give a little back, so editors that lay text out slightly taller (Google Docs,
    WPS...) don't push the page's last lines onto a new page. Normal spacing stays exact."""
    gap = max(0.0, gap)
    return gap if gap <= 24 else 24 + (gap - 24) * 0.85


# ---------------------------------------------------------------- layout: rows and columns

class Region:
    """A rectangle of the page being filled from top to bottom (page body or a table cell)."""

    def __init__(self, container, x0, x1, y0):
        self.c = container       # docx Document body or _Cell
        self.x0, self.x1 = x0, x1
        self.cursor = y0         # page y where the last written thing ended
        self.used = False        # cells start with one empty paragraph we reuse
        self.reuse = None        # empty paragraph Word put after a nested table
        self.pending_gap = False
        self.is_cell = hasattr(container, "_tc")

    def paragraph(self):
        self.pending_gap = False
        if self.reuse is not None:
            p, self.reuse = self.reuse, None
            self.used = True
            return p
        if not self.used and self.is_cell:
            self.used = True
            return self.c.paragraphs[0]
        self.used = True
        return self.c.add_paragraph()

    def add_table(self, rows, cols):
        if self.is_cell:
            if not self.used:   # the cell's own empty paragraph would sit above the table
                p = self.c.paragraphs[0]._p
                p.getparent().remove(p)
            tbl = self.c.add_table(rows, cols)
            # python-docx adds an empty paragraph after a table in a cell: shrink it and reuse it next
            self.reuse = tiny_paragraph(self.c.paragraphs[-1])
        else:
            tbl = self.c.add_table(rows, cols)
        self.used = True
        return tbl


def _bands(items, tol=1.0):
    """Split items into horizontal bands that no item crosses."""
    items = sorted(items, key=lambda it: it.y0)
    bands, cur, bottom = [], [], None
    for it in items:
        same_rule = (isinstance(it, Rule) and cur and all(isinstance(c, Rule) for c in cur)
                     and abs(it.y - cur[0].y) < 0.8)
        if cur and it.y0 > bottom - tol and not same_rule:
            bands.append(cur)
            cur, bottom = [], None
        cur.append(it)
        bottom = it.y1 if bottom is None else max(bottom, it.y1)
    if cur:
        bands.append(cur)
    return bands


def _columns(items, min_gap=6.0):
    """Split a band into side-by-side columns where a vertical gap runs through all of it."""
    items = sorted(items, key=lambda it: it.x0)
    cols, cur, right = [], [], None
    for it in items:
        if cur and it.x0 > right + min_gap:
            cols.append(cur)
            cur, right = [], None
        cur.append(it)
        right = it.x1 if right is None else max(right, it.x1)
    if cur:
        cols.append(cur)
    return cols


class Writer:
    def __init__(self):
        self.doc = Document()
        st = self.doc.styles["Normal"]
        st.font.name = "Arial"
        st.font.size = Pt(10)
        pf = st.paragraph_format
        pf.space_before = Pt(0)
        pf.space_after = Pt(0)
        pf.widow_control = False
        self.first_page = True

    # ------------------------------------------------ pages

    def add_page(self, L: PageLayout):
        items = [it for it in L.items if it.x1 - it.x0 > 0.5]
        if self.first_page:
            sec = self.doc.sections[0]
            self.first_page = False
        else:
            sec = self.doc.add_section(WD_SECTION.NEW_PAGE)
            # the paragraph that carries the previous section break must take no room
            prev = self.doc.paragraphs[-1] if self.doc.paragraphs else None
            if prev is not None and not prev.text:
                tiny_paragraph(prev)
        sec.page_width = Pt(L.width)
        sec.page_height = Pt(L.height)
        if items:
            left = max(0.0, min(it.x0 for it in items) - 1)
            right = max(0.0, L.width - max(it.x1 for it in items) - 1)
            top = max(0.0, min(it.y0 for it in items) - 2)
            bottom = max(0.0, L.height - max(it.y1 for it in items))
        else:
            left = right = top = 36.0
            bottom = 36.0
        bottom = min(bottom * 0.2, 8.0)
        sec.left_margin, sec.right_margin = Pt(left), Pt(right)
        sec.top_margin, sec.bottom_margin = Pt(top), Pt(bottom)
        sec.header_distance = Pt(0)
        sec.footer_distance = Pt(0)
        sec.gutter = Pt(0)
        body = Region(self.doc, left, L.width - right, top)
        self.fill(body, items, L)
        if not items:
            tiny_paragraph(self.doc.add_paragraph())

    def save(self, path: str):
        _tidy_sizes(self.doc.element)
        _normalise(self.doc.element)
        body = self.doc.element.body
        blocks = [k for k in body.iterchildren() if k.tag in (qn("w:p"), qn("w:tbl"))]
        if blocks and blocks[-1].tag == qn("w:tbl"):
            tiny_paragraph(self.doc.add_paragraph())     # Word always ends a document with a paragraph
        self.doc.save(path)

    # ------------------------------------------------ recursive layout

    def fill(self, region: Region, items, L: PageLayout):
        pending: list = []          # consecutive single-column bands: one leaf, so paragraphs can span them

        def flush():
            if pending:
                self.leaf(region, list(pending), L)
                pending.clear()
        for band in _bands(items):
            if all(isinstance(it, Rule) for it in band):
                flush()
                self.rules(region, band)
                continue
            cols = _columns(band) if len(band) > 1 else [band]
            if len(cols) == 1 and _stacked(band):
                # lines on staggered baselines (e.g. a two-line column header beside one-line ones):
                # split them into their aligned pieces and lay those out as columns
                pieces = [Line([g], ln.shade) if isinstance(ln, Line) else ln
                          for ln in band for g in (ln.segs if isinstance(ln, Line) else [None])]
                split = _columns(pieces)
                if len(split) > 1:
                    cols = split
            if len(cols) > 1 and not self._single_line_row(cols):
                flush()
                self.columns(region, cols, L)
            else:
                pending.extend(band)
        flush()

    @staticmethod
    def _single_line_row(cols) -> bool:
        """Pieces of one visual line (e.g. 'Title ..... Date') read better as a tabbed line."""
        if not all(len(c) == 1 and isinstance(c[0], Line) for c in cols):
            return False
        bases = [c[0].base for c in cols]
        return max(bases) - min(bases) < 0.6 * min(c[0].size for c in cols)

    def columns(self, region: Region, cols, L: PageLayout):
        y0 = min(it.y0 for c in cols for it in c)
        y1 = max(it.y1 for c in cols for it in c)
        # column edges: split the gaps between them
        edges = [region.x0]
        for a, b in zip(cols, cols[1:]):
            edges.append((max(it.x1 for it in a) + min(it.x0 for it in b)) / 2)
        edges.append(region.x1)
        widths = [max(edges[i + 1] - edges[i], 2) for i in range(len(cols))]
        self._space(region, y0)
        tbl = region.add_table(1, len(cols))
        tbl.alignment = WD_TABLE_ALIGNMENT.LEFT
        table_borders(tbl)
        table_fixed(tbl, widths)
        cell_margins(tbl, table=True)
        row_height(tbl.rows[0], y1 - y0)
        for i, (col, cell) in enumerate(zip(cols, tbl.rows[0].cells)):
            cell_width(cell, widths[i])
            cell_valign(cell)
            for r, color in L.shades:
                cr = pymupdf.Rect(edges[i], y0, edges[i + 1], y1)
                if r.contains(cr) or (r & cr).get_area() > 0.85 * cr.get_area():
                    cell_fill(cell, color)
            sub = Region(cell, edges[i], edges[i + 1], y0)
            self.fill(sub, col, L)
            if not sub.used:
                tiny_paragraph(cell.paragraphs[0])
        region.cursor = y1
        region.pending_gap = True   # two tables in a row would merge in Word

    def _space(self, region: Region, top: float):
        """Before a table: a hairline paragraph that also carries the vertical gap."""
        gap = top - region.cursor
        if region.reuse is not None or gap > 1.5 or region.pending_gap:
            p = tiny_paragraph(region.paragraph())
            p.paragraph_format.space_before = Pt(max(0.0, slack(gap - TINY) - GDOCS_GIVE))
            region.cursor = max(top, region.cursor + TINY)

    # ------------------------------------------------ leaf content

    def leaf(self, region: Region, band, L: PageLayout):
        items = sorted(band, key=lambda it: (it.y0, it.x0))
        lines = [it for it in items if isinstance(it, Line)]
        right_edge = max((ln.x1 for ln in lines), default=region.x1)
        i = 0
        while i < len(items):
            it = items[i]
            if isinstance(it, Line):
                group = [it]
                j = i + 1
                while j < len(items) and isinstance(items[j], Line) and self._continues(group, items[j], right_edge):
                    group.append(items[j])
                    j += 1
                self.paragraph(region, group, right_edge)
                i = j
                continue
            if isinstance(it, Table):
                self.table(region, it, L)
            elif isinstance(it, Image):
                self.image(region, it)
            elif isinstance(it, Rule):
                self.rule(region, it)
            i += 1

    @staticmethod
    def _continues(group: list[Line], nxt: Line, right_edge: float) -> bool:
        """Is `nxt` the next wrapped line of the paragraph in `group`?"""
        last = group[-1]
        if len(nxt.segs) != 1 or len(last.segs) > 2 or (len(last.segs) == 2 and not _is_bullet(last.segs[0])):
            return False
        if _is_bullet(nxt.segs[0]) or nxt.shade != last.shade:
            return False
        if abs(nxt.size - last.size) > 0.6:
            return False
        pitch = nxt.base - last.base
        if pitch <= 0 or pitch > 1.75 * last.size:
            return False
        if len(group) > 1:
            prev_pitch = group[-1].base - group[-2].base
            if abs(pitch - prev_pitch) > 0.2 * prev_pitch + 0.5:
                return False
        body_x = last.segs[-1].x0
        if abs(nxt.x0 - body_x) > 3 and abs(nxt.x0 - group[0].segs[-1].x0) > 3:
            # centred paragraph lines have different starts but a shared centre
            c1, c2 = (last.x0 + last.x1) / 2, (nxt.x0 + nxt.x1) / 2
            if abs(c1 - c2) > 3:
                return False
        first_word = nxt.segs[0].text.split(" ")[0]
        room = right_edge - last.x1
        need = len(first_word) * nxt.size * 0.62 + nxt.size * 0.4
        return room < need

    def cell_paragraph(self, region: Region, group: list[Line]):
        """Text inside a table cell: keep the original line breaks and keep it inside the cell."""
        first, last = group[0], group[-1]
        n = len(group)
        size = max(ln.size for ln in group)
        pitch = (last.base - first.base) / (n - 1) if n > 1 else size * 1.18
        pitch = max(pitch, size * 0.95)
        top = first.base - ASC * pitch
        p = region.paragraph()
        pf = p.paragraph_format
        pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        pf.line_spacing = Pt(pitch)
        pf.space_after = Pt(0)
        pf.space_before = Pt(slack(top - region.cursor))
        region.cursor = top + n * pitch
        avail = max(1.0, region.x1 - region.x0)
        centre = (region.x0 + region.x1) / 2
        widths = [ln.x1 - ln.x0 for ln in group]
        if all(abs((ln.x0 + ln.x1) / 2 - centre) < max(1.5, 0.1 * avail) for ln in group) \
                and min(ln.x0 for ln in group) - region.x0 > 1:
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            indent = 0.0
        elif all(region.x1 - ln.x1 < 1.5 for ln in group) and min(ln.x0 for ln in group) - region.x0 > 2:
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            indent = 0.0
        else:
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            indent = max(0.0, min(min(ln.x0 for ln in group) - region.x0, avail - max(widths) - 0.5))
            pf.left_indent = Pt(indent)
        limit = avail - indent - 0.4
        scale = fit_scale(group, [limit] * n, flowing=False, tight=True)
        spacing = _fit_spacing(group, limit=limit, per_line=True) if scale >= 1.0 else {}
        for li, ln in enumerate(group):
            if li:
                p.add_run().add_break()
            for si, seg in enumerate(ln.segs):
                if si:
                    self._run(p, " ", seg.spans[0], 0.0, region, scale)
                for sp in seg.spans:
                    self._run(p, sp.text.lstrip(" ") if sp is ln.segs[0].spans[0] else sp.text, sp,
                              spacing.get(id(seg), 0.0), region, scale)

    def paragraph(self, region: Region, group: list[Line], right_edge: float):
        first, last = group[0], group[-1]
        n = len(group)
        size = max(ln.size for ln in group)
        pitch = (last.base - first.base) / (n - 1) if n > 1 else size * 1.18
        pitch = max(pitch, size * 0.95)
        top = first.base - ASC * pitch
        p = region.paragraph()
        pf = p.paragraph_format
        pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        pf.line_spacing = Pt(pitch)
        pf.space_after = Pt(0)

        shade = first.shade
        pad_top = pad_bottom = 0.0
        if shade:
            r, color = shade
            para_shading(p, color)
            pad_top = min(31.0, max(0.0, top - r.y0))
            pad_bottom = min(31.0, max(0.0, r.y1 - (top + n * pitch)))
            pad_l = min(31.0, max(0.0, first.x0 - r.x0))
            pad_r = min(31.0, max(0.0, r.x1 - max(ln.x1 for ln in group)))
            para_borders(p, {"top": (1, color, pad_top), "bottom": (1, color, pad_bottom),
                             "left": (1, color, pad_l), "right": (1, color, pad_r)})
            top -= pad_top
        gap = top - region.cursor
        if getattr(region, "pending_gap", False):
            region.pending_gap = False
        pf.space_before = Pt(slack(gap))
        region.cursor = top + pad_top + n * pitch + pad_bottom

        # horizontal placement
        width = region.x1 - region.x0
        x_left = min(ln.x0 for ln in group)
        x_right = max(ln.x1 for ln in group)
        centre = (region.x0 + region.x1) / 2
        line_centres = [(ln.x0 + ln.x1) / 2 for ln in group]
        segs1 = first.segs
        bullet = _is_bullet(segs1[0]) and len(segs1) == 2
        align = WD_ALIGN_PARAGRAPH.LEFT
        if n == 1 and len(segs1) == 1:
            if abs(line_centres[0] - centre) < max(3.0, width * 0.012) and first.x0 - region.x0 > 12:
                align = WD_ALIGN_PARAGRAPH.CENTER
            elif region.x1 - first.x1 < 3 and first.x0 - region.x0 > width * 0.4:
                align = WD_ALIGN_PARAGRAPH.RIGHT
        elif n > 1 and all(abs(c - centre) < 4 for c in line_centres) and abs(first.x0 - last.x0) > 4:
            align = WD_ALIGN_PARAGRAPH.CENTER
        elif n >= 3 and all(abs(ln.x1 - x_right) < 2.5 for ln in group[:-1]) \
                and abs(group[0].x1 - right_edge) < 4:
            align = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.alignment = align

        tabs = []
        if align == WD_ALIGN_PARAGRAPH.CENTER:
            pf.left_indent = Pt(0)
            pf.right_indent = Pt(0)
        elif align == WD_ALIGN_PARAGRAPH.RIGHT:
            pf.right_indent = Pt(max(0.0, region.x1 - first.x1))
        else:
            if bullet:
                body = segs1[1].x0
                pf.left_indent = Pt(max(0.0, body - region.x0))
                pf.first_line_indent = Pt(segs1[0].x0 - body)
                tabs.append((body - region.x0, "left"))
            else:
                pf.left_indent = Pt(max(0.0, first.x0 - region.x0))
                if n > 1:
                    body = group[1].x0
                    if abs(body - first.x0) > 2:
                        pf.left_indent = Pt(max(0.0, body - region.x0))
                        pf.first_line_indent = Pt(first.x0 - body)
                for g in segs1[1:]:
                    if g is segs1[-1] and abs(g.x1 - right_edge) < 2.5 and g.x0 > centre - width * 0.1 \
                            and len(segs1) == 2 and region.x1 - g.x1 < 6:
                        tabs.append((g.x1 - region.x0, "right"))
                    else:
                        tabs.append((g.x0 - region.x0, "left"))
            if n > 1 and align == WD_ALIGN_PARAGRAPH.JUSTIFY:
                pf.right_indent = Pt(max(0.0, region.x1 - x_right))
            elif n > 1:
                pf.right_indent = Pt(max(0.0, region.x1 - x_right - size * 0.3))
            else:
                pf.right_indent = Pt(0)
        if shade:
            # the shaded box must end where it ends in the PDF, not at the margin
            r = shade[0]
            pad_r = min(31.0, max(0.0, r.x1 - x_right))
            pf.right_indent = Pt(max(0.0, region.x1 - r.x1 + pad_r))
            if align == WD_ALIGN_PARAGRAPH.CENTER:
                pad_l = min(31.0, max(0.0, first.x0 - r.x0))
                pf.left_indent = Pt(max(0.0, r.x0 - region.x0 + pad_l))
        for pos, kind in tabs:
            pf.tab_stops.add_tab_stop(Pt(max(0.0, pos)),
                                      WD_TAB_ALIGNMENT.RIGHT if kind == "right" else WD_TAB_ALIGNMENT.LEFT)

        # room for each line, then a font size that fits it (and letter spacing only to stretch)
        li_ind = pf.left_indent.pt if pf.left_indent is not None else 0.0
        fi_ind = pf.first_line_indent.pt if pf.first_line_indent is not None else 0.0
        ri_ind = pf.right_indent.pt if pf.right_indent is not None else 0.0
        if align in (WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.RIGHT):
            rooms = [width - li_ind - ri_ind] * n
        else:
            rooms = [width - ri_ind - (ln.x0 - region.x0) for ln in group]
            rooms[0] = width - ri_ind - li_ind - fi_ind - (0 if not bullet else 0)
        flowing = n > 1
        scale = fit_scale(group, rooms, flowing)
        spacing = _fit_spacing(group) if scale >= 1.0 else {}
        if flowing and align == WD_ALIGN_PARAGRAPH.LEFT and n > 1:
            # give wrapped text a little more room so editors with slightly wider text wrap in the same places
            pf.right_indent = Pt(max(0.0, ri_ind - size * 0.6))
        for li, ln in enumerate(group):
            for si, seg in enumerate(ln.segs):
                if si > 0:
                    p.add_run("\t")
                elif li > 0:
                    if align in (WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.RIGHT):
                        p.add_run().add_break()     # centred lines (titles, addresses) keep their breaks
                    elif not ln.segs[0].spans[0].text.startswith(" "):
                        self._run(p, " ", ln.segs[0].spans[0], 0.0, region, scale)
                for sp in seg.spans:
                    self._run(p, sp.text, sp, spacing.get(id(seg), 0.0), region, scale)

    def _run(self, p, text, sp, spacing, region, scale=1.0):
        if not text:
            return
        parent = p
        if sp.link:
            parent_el = add_hyperlink(p, sp.link)
            run = p.add_run(text)
            parent_el.append(run._r)
        else:
            run = parent.add_run(text)
        f = run.font
        fname = getattr(sp, "word_font", None) or "Arial"
        f.name = fname
        rpr = run._r.get_or_add_rPr()
        rfonts = rpr.find(qn("w:rFonts"))
        if rfonts is not None:
            for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
                rfonts.set(qn(a), fname)
        f.size = Pt(max(1.0, math.floor(sp.size * scale * 2 + 0.25) / 2 if scale < 1 else round(sp.size * 2) / 2))
        f.bold = sp.bold
        f.italic = sp.italic
        if sp.underline or sp.link:
            f.underline = True
        col = sp.color if isinstance(sp.color, int) else 0
        if col:
            f.color.rgb = RGBColor((col >> 16) & 255, (col >> 8) & 255, col & 255)
        if abs(spacing) >= 0.05:
            run_spacing(run, spacing)

    # ------------------------------------------------ tables, images, rules

    def table(self, region: Region, t: Table, L: PageLayout):
        self._space(region, t.y0)
        widths = [t.xs[i + 1] - t.xs[i] for i in range(len(t.xs) - 1)]
        R = len(t.ys) - 1
        tbl = region.add_table(R, len(widths))
        table_borders(tbl)
        indent = t.x0 - region.x0
        table_fixed(tbl, widths, indent)
        cell_margins(tbl, 0, PAD, 0, PAD, table=True)
        for r in range(R):
            # borders are drawn inside the row height in the PDF but added to it in Word
            bw = max((c.borders.get("top", (0, ""))[0] for c in t.cells if c.r0 == r), default=0.0)
            row_height(tbl.rows[r], max(1.0, t.ys[r + 1] - t.ys[r] - bw))
        for c in t.cells:
            cell = tbl.cell(c.r0, c.c0)
            if c.r1 - c.r0 > 1 or c.c1 - c.c0 > 1:
                cell = cell.merge(tbl.cell(c.r1 - 1, c.c1 - 1))
            cell_width(cell, sum(widths[c.c0:c.c1]))
            cell_borders(cell, c.borders)
            if c.fill:
                cell_fill(cell, c.fill)
            lines = sorted(c.lines, key=lambda ln: ln.base)
            if not lines:
                tiny_paragraph(cell.paragraphs[0])
                continue
            # vertical position of text inside the cell
            top_text = min(ln.base - ASC * ln.size * 1.18 for ln in lines)
            bottom_text = max(ln.base + (1 - ASC) * ln.size * 1.18 for ln in lines)
            room_top, room_bottom = top_text - c.rect.y0, c.rect.y1 - bottom_text
            if abs(room_top - room_bottom) < 1.5 or room_top > room_bottom * 1.8 and room_bottom < 1.5:
                cell_valign(cell, "center" if abs(room_top - room_bottom) < 1.5 else "bottom")
                start = top_text
            else:
                cell_valign(cell, "top")
                start = c.rect.y0
            sub = Region(cell, c.rect.x0 + PAD, c.rect.x1 - PAD, start)
            i = 0
            while i < len(lines):           # lines with a steady spacing form one paragraph
                group = [lines[i]]
                j = i + 1
                while j < len(lines) and abs(lines[j].size - group[-1].size) < 0.6 \
                        and 0 < lines[j].base - group[-1].base <= 1.7 * group[-1].size \
                        and len(lines[j].segs) == 1 and len(group[-1].segs) == 1:
                    group.append(lines[j])
                    j += 1
                self.cell_paragraph(sub, group)
                i = j
        region.cursor = t.y1
        region.pending_gap = True

    def image(self, region: Region, im: Image):
        p = region.paragraph()
        pf = p.paragraph_format
        pf.space_before = Pt(slack(im.y0 - region.cursor))
        pf.space_after = Pt(0)
        pf.left_indent = Pt(max(0.0, im.x0 - region.x0))
        pf.line_spacing_rule = WD_LINE_SPACING.SINGLE
        try:
            run = p.add_run()
            run.add_picture(io.BytesIO(im.data), width=Pt(max(1.0, im.x1 - im.x0)),
                            height=Pt(max(1.0, im.y1 - im.y0)))
            run.font.size = Pt(1)
        except Exception:
            pass
        rpr = _ppr(p).find(qn("w:rPr"))
        if rpr is None:
            rpr = _el("w:rPr")
            _ppr(p).append(rpr)
        rpr.append(_el("w:sz", **{"w:val": 2}))
        region.cursor = im.y1
        region.pending_gap = False

    def rule(self, region: Region, ru: Rule):
        self.rules(region, [ru])

    def rules(self, region: Region, rules: list[Rule]):
        """Horizontal lines at one height: a 1pt paragraph whose underlined tabs draw them."""
        rules = sorted(rules, key=lambda r: r.x0)
        width = max(r.width for r in rules)
        # a small font keeps the line short in editors that won't clip it (Google Docs); a thick
        # underline keeps the stroke close to the original's weight
        size = 2.0
        heavy = width > 0.35
        offset = 1.0 + 0.13 * size          # where the underline lands below the paragraph top
        y = sum(r.y for r in rules) / len(rules)
        p = region.paragraph()
        pf = p.paragraph_format
        pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        pf.line_spacing = Pt(1)
        pf.space_after = Pt(0)
        top = y - offset
        pf.space_before = Pt(max(0.0, slack(top - region.cursor) - (GDOCS_GIVE - 0.8)))
        pf.left_indent = Pt(0)
        pf.right_indent = Pt(0)
        x = region.x0
        for r in rules:
            a, b = max(r.x0, x), min(r.x1, region.x1)
            if b - a < 0.5:
                continue
            for pos, under in ((a, False), (b, True)):
                if pos - region.x0 > 0.05:
                    pf.tab_stops.add_tab_stop(Pt(pos - region.x0), WD_TAB_ALIGNMENT.LEFT)
                    run = p.add_run("\t")
                    run.font.size = Pt(size)
                    if under:
                        run.underline = WD_UNDERLINE.THICK if heavy else True
                        run.font.color.rgb = RGBColor.from_string(r.color.lstrip("#").upper()[:6] or "000000")
            x = b
        rpr = _el("w:rPr")
        rpr.append(_el("w:sz", **{"w:val": 2}))
        _ppr(p).append(rpr)
        region.cursor = max(region.cursor, top) + 1
        region.pending_gap = False

def _stacked(band) -> bool:
    """Do text lines in this band overlap each other vertically (staggered baselines)?"""
    lines = sorted((it for it in band if isinstance(it, Line)), key=lambda ln: ln.base)
    for a, b in zip(lines, lines[1:]):
        if b.y0 < a.y1 - 1 and b.base - a.base > 0.3 * min(a.size, b.size):
            return True
    return False


def _is_bullet(seg) -> bool:
    t = seg.text.strip()
    return len(t) <= 2 and bool(t) and (t[0] in "•●▪■◦○◆◇►▶–·*✓✔➢➤-" or re.fullmatch(r"\d{1,2}[.)]", t) is not None
                                         or re.fullmatch(r"[a-zA-Z][.)]", t) is not None)


def _is_ocr(spans) -> bool:
    """OCR word boxes are loose: don't stretch letters far to fill them."""
    return any("GlyphLess" in sp.font for sp in spans)


def _natural(ln_or_seg) -> float:
    return sum(text_width(sp.text, sp.word_font, sp.bold, sp.italic, round(sp.size * 2) / 2)
               for sp in ln_or_seg.spans)


def fit_scale(group: list[Line], avail: list[float], flowing: bool, tight: bool = False) -> float:
    """Font-size factor so the text fits its room in the Word font WITHOUT letter spacing
    (Google Docs and others ignore letter spacing; a line that's too wide wraps and pushes the page over).
    avail: room for each line. flowing: the paragraph rewraps, so only the total matters."""
    need = []
    for ln, room in zip(group, avail):
        if len(ln.segs) > 1:
            # tabbed pieces: each must fit before the next one starts
            for a, b in zip(ln.segs, ln.segs[1:]):
                nat = _natural(a)
                if nat > 0:
                    need.append(max(1.0, b.x0 - a.x0 - 2) / nat)
            last = ln.segs[-1]
            nat = _natural(last)
            if nat > 0:
                need.append(max(1.0, room - (last.x0 - ln.x0)) / nat)
        else:
            nat = _natural(ln)
            if nat > 0 and not flowing:
                need.append(room / nat)
    if flowing:
        total_nat = sum(_natural(ln) for ln in group if len(ln.segs) == 1)
        total_room = sum(room for ln, room in zip(group, avail) if len(ln.segs) == 1)
        # the last line is usually short: compare against the room the other lines really use
        if len(group) > 1 and total_nat:
            last_room = avail[-1]
            total_room -= last_room - min(last_room, _natural(group[-1]) * 1.02)
            need.append(total_room / total_nat)
    if not need:
        return 1.0
    if tight:
        # table cells can't grow sideways: editors that round tiny text wider (Google Docs) need real room
        size = max(sp.size for ln in group for sp in ln.spans)
        k = min(need) * 0.92 - 0.8 / max(1.0, min(_natural(ln) for ln in group if ln.spans) or 1.0)
        return max(0.7, min(1.0, k))
    k = min(need) * 0.985                  # a little slack for rounding between editors
    return max(0.78, min(1.0, k))


def _fit_spacing(group: list[Line], limit: float | None = None, per_line: bool = False) -> dict:
    """Letter spacing per segment so text keeps its original width in the Word font.
    `limit` caps a line's width (e.g. the inside of a table cell) so it never wraps."""
    out = {}
    para_target = para_measured = 0.0
    para_chars = 0
    singles = []
    for ln in group:
        line_w = ln.x1 - ln.x0
        for seg in ln.segs:
            target = seg.x1 - seg.x0
            if limit is not None and line_w > limit - 0.3:
                target *= max(0.5, (limit - 0.3) / max(line_w, 1e-3))
            measured = 0.0
            chars = 0
            for sp in seg.spans:
                measured += text_width(sp.text, sp.word_font, sp.bold, sp.italic, round(sp.size * 2) / 2)
                chars += len(sp.text)
            if chars <= 1:
                continue
            if len(group) > 1 and not per_line:
                para_target += target
                para_measured += measured
                para_chars += chars
                singles.append(seg)
            else:
                size = max(sp.size for sp in seg.spans)
                low = -0.03 * size
                hi = 0.12 * size if _is_ocr(seg.spans) else 0.6 * size
                out[id(seg)] = max(low, min(hi, (target - measured) / chars - 0.01))
    if singles and para_chars:
        size = max(sp.size for ln in group for sp in ln.spans)
        val = (para_target - para_measured) / para_chars
        # no original line may come out wider than it was, or Word wraps it one word early
        for ln in group[:-1]:
            m = sum(text_width(sp.text, sp.word_font, sp.bold, sp.italic, round(sp.size * 2) / 2)
                    for sp in ln.spans)
            ch = sum(len(sp.text) for sp in ln.spans)
            if ch > 1:
                val = min(val, (ln.x1 - ln.x0 - m) / ch - 0.02)
        hi = 0.12 * size if _is_ocr([sp for ln in group for sp in ln.spans]) else 0.6 * size
        val = max(-0.03 * size, min(hi, val))
        for seg in singles:
            out[id(seg)] = val
    return out


def assign_fonts(L: PageLayout):
    """Pick the Word font for every span once per page."""
    def lines_of(it):
        if isinstance(it, Line):
            yield it
        elif isinstance(it, Table):
            for c in it.cells:
                yield from c.lines

    stats: dict[str, list[float]] = {}
    spans = [sp for it in L.items for ln in lines_of(it) for sp in ln.spans]
    for sp in spans:
        t = sp.text.strip()
        if len(t) >= 3:
            stats.setdefault(sp.font, []).append((sp.x1 - sp.x0) / max(1, len(sp.text)))
    cache = {}
    for sp in spans:
        key = (sp.font, sp.flags)
        if key not in cache:
            w = statistics.median(stats.get(sp.font, [sp.size * 0.5]))
            cache[key] = choose_font(sp.font, sp.flags, w, sp.size) if not L.scanned else "Arial"
        sp.word_font = cache[key]
