"""Read a PDF page into layout pieces: text lines (with exact fonts and positions), tables,
images, rules and shaded boxes.  Works for normal PDFs and, via OCR, for scanned pages.

All coordinates are in points, in the page's *displayed* orientation (rotation applied).
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field, replace

import pymupdf

BULLETS = "•●▪■◦○◆◇►▶–-·*✓✔➢➤"
WHITE = 0.92  # colour components above this count as white (invisible lines)


# ---------------------------------------------------------------- data

@dataclass
class Span:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    base: float
    size: float
    font: str
    flags: int
    color: int
    bold: bool = False
    italic: bool = False
    underline: bool = False
    link: str | None = None
    ink: float = 0.0
    cx: list | None = None       # x of each character's left edge, plus the right edge


def split_span(s: Span, a: float, b: float) -> list[Span]:
    """Cut a span into the parts before, inside and after the x range [a, b] (by character)."""
    if not s.cx or len(s.cx) != len(s.text) + 1:
        return [s]
    idx = [i for i in range(len(s.text)) if a - 1 <= (s.cx[i] + s.cx[i + 1]) / 2 <= b + 1]
    if not idx:
        return [s]
    i0, i1 = idx[0], idx[-1] + 1
    parts = []
    for lo, hi in ((0, i0), (i0, i1), (i1, len(s.text))):
        if hi > lo and s.text[lo:hi].strip():
            parts.append(replace(s, text=s.text[lo:hi], x0=s.cx[lo], x1=s.cx[hi], cx=s.cx[lo:hi + 1]))
        elif hi > lo and parts:          # keep spaces with the previous part
            prev = parts[-1]
            parts[-1] = replace(prev, text=prev.text + s.text[lo:hi], x1=s.cx[hi], cx=prev.cx + s.cx[lo + 1:hi + 1])
    return parts or [s]


@dataclass
class Segment:
    """Words on one line that belong together; segments on a line are separated by wide gaps."""
    spans: list[Span]

    @property
    def x0(self): return self.spans[0].x0

    @property
    def x1(self): return self.spans[-1].x1

    @property
    def text(self): return "".join(s.text for s in self.spans)


@dataclass
class Line:
    segs: list[Segment]
    shade: tuple | None = None        # (Rect, rgb hex) of a filled box behind the line
    kind: str = "line"

    @property
    def spans(self): return [s for g in self.segs for s in g.spans]

    @property
    def x0(self): return self.segs[0].x0

    @property
    def x1(self): return self.segs[-1].x1

    @property
    def y0(self): return min(s.y0 for s in self.spans)

    @property
    def y1(self): return max(s.y1 for s in self.spans)

    @property
    def base(self): return statistics.median(s.base for s in self.spans)

    @property
    def size(self): return max(s.size for s in self.spans)

    @property
    def text(self): return "\t".join(g.text for g in self.segs)


@dataclass
class Cell:
    r0: int
    c0: int
    r1: int            # exclusive
    c1: int
    rect: pymupdf.Rect
    borders: dict = field(default_factory=dict)   # side -> (width_pt, hex) for drawn edges
    fill: str | None = None
    lines: list = field(default_factory=list)


@dataclass
class Table:
    xs: list[float]
    ys: list[float]
    cells: list[Cell]
    kind: str = "table"

    @property
    def x0(self): return self.xs[0]

    @property
    def x1(self): return self.xs[-1]

    @property
    def y0(self): return self.ys[0]

    @property
    def y1(self): return self.ys[-1]


@dataclass
class Image:
    rect: pymupdf.Rect
    data: bytes
    ext: str
    kind: str = "image"

    @property
    def x0(self): return self.rect.x0

    @property
    def x1(self): return self.rect.x1

    @property
    def y0(self): return self.rect.y0

    @property
    def y1(self): return self.rect.y1


@dataclass
class Rule:
    x0: float
    x1: float
    y: float
    width: float
    color: str
    kind: str = "rule"

    @property
    def y0(self): return self.y - max(self.width, 0.5) / 2

    @property
    def y1(self): return self.y + max(self.width, 0.5) / 2


@dataclass
class PageLayout:
    width: float
    height: float
    items: list          # Line | Table | Image | Rule (tables own the lines inside them)
    shades: list         # (Rect, hex) filled boxes
    scanned: bool = False


# ---------------------------------------------------------------- helpers

def hex_color(c) -> str:
    if c is None:
        return "000000"
    if isinstance(c, int):
        return f"{c:06X}"
    if len(c) == 1:
        c = (c[0], c[0], c[0])
    if len(c) == 4:  # CMYK
        k = c[3]
        c = tuple((1 - x) * (1 - k) for x in c[:3])
    return "".join(f"{max(0, min(255, round(v * 255))):02X}" for v in c[:3])


def is_white(c) -> bool:
    if c is None:
        return True
    if len(c) == 4:
        return all(v < 0.08 for v in c)
    return all(v >= WHITE for v in c)


def _cluster(values: list[float], tol: float) -> list[float]:
    out: list[list[float]] = []
    for v in sorted(values):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(g) / len(g) for g in out]


class _UF:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, a):
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


# ---------------------------------------------------------------- vector shapes

@dataclass
class Seg:
    """A straight horizontal ('h') or vertical ('v') line on the page."""
    o: str
    pos: float     # y for h, x for v
    a: float       # start (x for h, y for v)
    b: float
    width: float
    color: str


def collect_shapes(page, M):
    """Lines (as Segs), filled boxes and small dots from the page's vector drawings."""
    segs: list[Seg] = []
    boxes: list[tuple[pymupdf.Rect, str]] = []
    dots: list[tuple[pymupdf.Rect, str]] = []
    try:
        drawings = page.get_drawings()
    except Exception:
        drawings = []
    for d in drawings:
        stroke, fill = d.get("color"), d.get("fill")
        lw = d.get("width") or 0.5
        typ = d.get("type", "")
        for it in d["items"]:
            if it[0] == "l":
                p1, p2 = it[1] * M, it[2] * M
                if "s" not in typ or is_white(stroke):
                    continue
                if abs(p1.y - p2.y) < 0.8 and abs(p1.x - p2.x) > 1.5:
                    segs.append(Seg("h", (p1.y + p2.y) / 2, min(p1.x, p2.x), max(p1.x, p2.x), lw, hex_color(stroke)))
                elif abs(p1.x - p2.x) < 0.8 and abs(p1.y - p2.y) > 1.5:
                    segs.append(Seg("v", (p1.x + p2.x) / 2, min(p1.y, p2.y), max(p1.y, p2.y), lw, hex_color(stroke)))
                continue
            if it[0] == "re":
                r = pymupdf.Rect(it[1]) * M
            elif it[0] == "qu":
                q = it[1]
                r = pymupdf.Rect(q.rect) * M
                if not q.is_rectangular:
                    continue
            else:
                continue
            r.normalize()
            if "f" in typ and fill is not None and not is_white(fill):
                if r.height <= 2.6 and r.width > 1.5:
                    segs.append(Seg("h", (r.y0 + r.y1) / 2, r.x0, r.x1, max(r.height, 0.3), hex_color(fill)))
                elif r.width <= 2.6 and r.height > 1.5:
                    segs.append(Seg("v", (r.x0 + r.x1) / 2, r.y0, r.y1, max(r.width, 0.3), hex_color(fill)))
                elif r.width <= 8 and r.height <= 8:
                    dots.append((r, hex_color(fill)))
                else:
                    boxes.append((r, hex_color(fill)))
            if "s" in typ and stroke is not None and not is_white(stroke) and r.width > 2 and r.height > 2:
                c = hex_color(stroke)
                segs += [Seg("h", r.y0, r.x0, r.x1, lw, c), Seg("h", r.y1, r.x0, r.x1, lw, c),
                         Seg("v", r.x0, r.y0, r.y1, lw, c), Seg("v", r.x1, r.y0, r.y1, lw, c)]
    # curved shapes (circle bullets) come as bezier paths: treat small filled ones as dots
    for d in drawings:
        if d.get("fill") is not None and not is_white(d.get("fill")) and any(i[0] == "c" for i in d["items"]):
            r = pymupdf.Rect(d["rect"]) * M
            r.normalize()
            if r.width <= 8 and r.height <= 8:
                dots.append((r, hex_color(d["fill"])))
    return segs, boxes, dots


def raster_segments(page, dpi: int = 110) -> list[Seg]:
    """Find table lines drawn inside a scanned image (long straight runs of dark pixels)."""
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    w, h, s = pix.width, pix.height, pix.samples
    k = 72 / dpi
    dark = bytes((1 if v < 150 else 0) for v in range(256))
    min_h, min_v = int(30 / k), int(12 / k)       # lines at least ~30pt wide / ~12pt tall
    found: list[Seg] = []

    def runs(buf: bytes, min_len: int):
        mask = buf.translate(dark)
        i, n = 0, len(mask)
        while True:
            i = mask.find(1, i)
            if i < 0:
                return
            j = mask.find(0, i)
            j = n if j < 0 else j
            if j - i >= min_len:
                yield i, j
            i = j

    for y in range(h):
        for a, b in runs(s[y * w:(y + 1) * w], min_h):
            found.append(Seg("h", (y + 0.5) * k, a * k, b * k, k, "000000"))
    for x in range(w):
        for a, b in runs(s[x::w], min_v):
            found.append(Seg("v", (x + 0.5) * k, a * k, b * k, k, "000000"))
    return found


def merge_segs(segs: list[Seg]) -> list[Seg]:
    """Join pieces of the same line (and the pixel rows of one thick line)."""
    out = []
    for o in ("h", "v"):
        group = sorted((s for s in segs if s.o == o), key=lambda s: (s.pos, s.a))
        rows: list[list[Seg]] = []
        for s in group:
            if rows and s.pos - rows[-1][0].pos <= 1.6:
                rows[-1].append(s)
            else:
                rows.append([s])
        for row in rows:
            row.sort(key=lambda s: s.a)
            cur = None
            for s in row:
                if cur and s.a <= cur.b + 1.6:
                    cur.b = max(cur.b, s.b)
                    cur.width = max(cur.width, s.width)
                else:
                    if cur:
                        out.append(cur)
                    cur = Seg(o, statistics.mean(x.pos for x in row), s.a, s.b, s.width, s.color)
            if cur:
                out.append(cur)
    return out


# ---------------------------------------------------------------- tables

def find_tables(segs: list[Seg], boxes) -> tuple[list[Table], list[Seg]]:
    """Lattice tables from line segments. Returns (tables, segments not used by any table)."""
    hs = [s for s in segs if s.o == "h"]
    vs = [s for s in segs if s.o == "v"]
    n = len(hs) + len(vs)
    allsegs = hs + vs
    uf = _UF(n)
    tol = 2.0
    for i, h in enumerate(hs):
        for j, v in enumerate(vs):
            if h.a - tol <= v.pos <= h.b + tol and v.a - tol <= h.pos <= v.b + tol:
                uf.union(i, len(hs) + j)
    comps: dict[int, list[int]] = {}
    for i in range(n):
        comps.setdefault(uf.find(i), []).append(i)
    tables, used = [], set()
    for members in comps.values():
        ch = [allsegs[i] for i in members if allsegs[i].o == "h"]
        cv = [allsegs[i] for i in members if allsegs[i].o == "v"]
        if len(ch) < 2 or len(cv) < 2:
            continue
        xs = _cluster([v.pos for v in cv], 2.0)
        ys = _cluster([h.pos for h in ch], 2.0)
        if len(xs) < 2 or len(ys) < 2 or xs[-1] - xs[0] < 20 or ys[-1] - ys[0] < 6:
            continue
        t = _grid(xs, ys, ch, cv, boxes)
        if t:
            tables.append(t)
            used.update(members)
    rest = [allsegs[i] for i in range(n) if i not in used]
    return tables, rest


def _covers(segs, pos, a, b, frac=0.6) -> Seg | None:
    need = (b - a) * frac
    best = None
    for s in segs:
        if abs(s.pos - pos) <= 2.0:
            ov = min(b, s.b) - max(a, s.a)
            if ov >= need:
                best = s
                break
    return best


def _grid(xs, ys, hs, vs, boxes) -> Table | None:
    R, C = len(ys) - 1, len(xs) - 1
    uf = _UF(R * C)
    for r in range(R):
        for c in range(C - 1):
            if not _covers(vs, xs[c + 1], ys[r], ys[r + 1]):
                uf.union(r * C + c, r * C + c + 1)
    for r in range(R - 1):
        for c in range(C):
            if not _covers(hs, ys[r + 1], xs[c], xs[c + 1]):
                uf.union(r * C + c, (r + 1) * C + c)
    groups: dict[int, list[tuple[int, int]]] = {}
    for r in range(R):
        for c in range(C):
            groups.setdefault(uf.find(r * C + c), []).append((r, c))
    cells = []
    for g in groups.values():
        r0, r1 = min(x[0] for x in g), max(x[0] for x in g) + 1
        c0, c1 = min(x[1] for x in g), max(x[1] for x in g) + 1
        if len(g) != (r1 - r0) * (c1 - c0):      # not a rectangle: split back into single cells
            for r, c in g:
                cells.append(Cell(r, c, r + 1, c + 1, pymupdf.Rect(xs[c], ys[r], xs[c + 1], ys[r + 1])))
            continue
        cells.append(Cell(r0, c0, r1, c1, pymupdf.Rect(xs[c0], ys[r0], xs[c1], ys[r1])))
    # a lone box that is mostly empty space around lots of content is a frame, decided later
    for cell in cells:
        r = cell.rect
        for side, (o, pos, a, b) in {"top": ("h", r.y0, r.x0, r.x1), "bottom": ("h", r.y1, r.x0, r.x1),
                                     "left": ("v", r.x0, r.y0, r.y1), "right": ("v", r.x1, r.y0, r.y1)}.items():
            s = _covers(hs if o == "h" else vs, pos, a, b, 0.5)
            if s:
                cell.borders[side] = (s.width, s.color)
        for br, color in boxes:
            inter = pymupdf.Rect(br) & r
            if not inter.is_empty and inter.get_area() >= 0.8 * r.get_area():
                cell.fill = color
    cells.sort(key=lambda c: (c.r0, c.c0))
    return Table(list(xs), list(ys), cells)


# ---------------------------------------------------------------- text

_STYLE_BOLD = re.compile(r"bold|black|heavy|semibold|demibold|demi\b|extrabold|ultrabold|\bsb\b|-bd|,bd", re.I)
_STYLE_ITALIC = re.compile(r"italic|oblique|\bit\b|-it$|,it$|kursiv", re.I)


def font_style(name: str, flags: int) -> tuple[bool, bool]:
    base = name.split("+", 1)[-1]
    style = re.split(r"[-,]", base, 1)[1] if re.search(r"[-,]", base) else base
    bold = bool(flags & 16) or bool(_STYLE_BOLD.search(style)) or bool(_STYLE_BOLD.search(base[-12:]))
    italic = bool(flags & 2) or bool(_STYLE_ITALIC.search(style))
    return bold, italic


def extract_spans(tp_page, textpage, M) -> list[Span]:
    """Pieces of text from rawdict, split at wide gaps so columns stay apart."""
    raw = tp_page.get_text("rawdict", textpage=textpage,
                           flags=pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_PRESERVE_LIGATURES
                           | pymupdf.TEXT_MEDIABOX_CLIP)
    out: list[Span] = []
    for b in raw["blocks"]:
        if b.get("type") != 0:
            continue
        for ln in b["lines"]:
            dx, dy = ln["dir"]
            vx = dx * M.a + dy * M.c
            vy = dx * M.b + dy * M.d
            if abs(vy) > 0.08 * abs(vx) or vx <= 0:      # skip vertical / upside-down text
                continue
            for sp in ln["spans"]:
                chars = sp["chars"]
                if not chars:
                    continue
                size = sp["size"]
                sb = pymupdf.Rect(sp["bbox"]) * M
                if "GlyphLess" in sp["font"]:
                    # OCR text: Tesseract's size guess is often off; the box height is reliable
                    size = max(3.0, min(size, sb.height / 1.33))
                gap_split = max(size * 0.9, 4.5)
                piece: list = []
                last_x1 = None
                pieces = []
                for ch in chars:
                    r = pymupdf.Rect(ch["bbox"]) * M
                    if ch["c"].isspace():
                        if piece:
                            piece.append((ch["c"], r))
                        continue
                    if piece and last_x1 is not None and r.x0 - last_x1 > gap_split:
                        pieces.append(piece)
                        piece = []
                    piece.append((ch["c"], r))
                    last_x1 = r.x1
                if piece:
                    pieces.append(piece)
                origin = pymupdf.Point(sp["origin"]) * M
                for pc in pieces:
                    while pc and pc[-1][0].isspace():
                        pc.pop()
                    if not pc:
                        continue
                    text = "".join(c for c, _ in pc)
                    x0 = pc[0][1].x0
                    x1 = max(r.x1 for _, r in pc)
                    cx = [r.x0 for _, r in pc] + [x1]
                    bold, italic = font_style(sp["font"], sp["flags"])
                    out.append(Span(text, x0, sb.y0, x1, sb.y1, origin.y, size, sp["font"], sp["flags"],
                                    sp["color"], bold, italic, cx=cx))
    return out


def group_lines(spans: list[Span]) -> list[Line]:
    """Spans sharing a baseline form a line; wide gaps split it into segments."""
    spans = sorted(spans, key=lambda s: (round(s.base, 1), s.x0))
    rows: list[list[Span]] = []
    for s in spans:
        placed = False
        for row in rows[-6:]:
            ref = row[0]
            tol = 0.38 * min(ref.size, s.size)
            if abs(ref.base - s.base) <= tol:
                row.append(s)
                placed = True
                break
        if not placed:
            rows.append([s])
    lines = []
    for row in rows:
        row.sort(key=lambda s: s.x0)
        segs: list[list[Span]] = [[row[0]]]
        for s in row[1:]:
            prev = segs[-1][-1]
            gap = s.x0 - prev.x1
            if gap > max(0.9 * max(prev.size, s.size), 4.5) or gap < -2:
                segs.append([s])
            else:
                if gap > 0.18 * min(prev.size, s.size) and not prev.text.endswith(" ") and not s.text.startswith(" "):
                    s = replace(s, text=" " + s.text)
                segs[-1].append(s)
        lines.append(Line([Segment(g) for g in segs]))
    return lines


def mark_ink(lines: list[Line], page, M, force_all: bool = False):
    """Fonts without real names (Type3, OCR) carry no weight: judge bold by how much ink they leave."""
    targets = [s for ln in lines for s in ln.spans
               if force_all or "type3" in s.font.lower() or s.font.lower().startswith(("glyphless", "t3"))]
    if not targets:
        return
    dpi = 144
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    k = dpi / 72
    w, h, buf = pix.width, pix.height, pix.samples
    for s in targets:
        x0, x1 = max(0, int(s.x0 * k)), min(w, int(s.x1 * k) + 1)
        # measure the core of the glyphs: from baseline up to ~x-height
        y0 = max(0, int((s.base - 0.55 * s.size) * k))
        y1 = min(h, int((s.base - 0.05 * s.size) * k) + 1)
        if x1 - x0 < 2 or y1 - y0 < 2:
            continue
        tot = 0
        for y in range(y0, y1):
            row = buf[y * w + x0:y * w + x1]
            tot += 255 * len(row) - sum(row)
        s.ink = tot / (255 * (x1 - x0) * (y1 - y0))
    by_font: dict[str, list[float]] = {}
    weights: dict[str, int] = {}
    for s in targets:
        by_font.setdefault(s.font, []).append(s.ink)
        weights[s.font] = weights.get(s.font, 0) + len(s.text)
    if force_all:   # OCR: one pseudo font, judge each span against the page median
        med = statistics.median(s.ink for s in targets) or 1e-6
        for s in targets:
            s.bold = s.ink > 1.45 * med and len(s.text.strip()) >= 2
        return
    body = max(weights, key=weights.get)
    ref = statistics.median(by_font[body]) or 1e-6
    for s in targets:
        if s.font != body:
            s.bold = statistics.median(by_font[s.font]) > 1.25 * ref


# ---------------------------------------------------------------- images

def _image_bytes(doc, page, info, M) -> tuple[bytes, str] | None:
    rect = pymupdf.Rect(info["bbox"]) * M
    rect.normalize()
    clip = rect & pymupdf.Rect(0, 0, page.rect.width, page.rect.height)
    if clip.is_empty or clip.width < 3 or clip.height < 3:
        return None
    xref = info.get("xref", 0)
    tr = info.get("transform", (1, 0, 0, 1, 0, 0))
    plain = abs(tr[1]) < 1e-3 and abs(tr[2]) < 1e-3 and tr[0] > 0 and tr[3] > 0 and page.rotation == 0
    clipped = clip.get_area() < 0.97 * rect.get_area()
    if xref and plain and not clipped:
        try:
            smask = doc.xref_get_key(xref, "SMask")
            has_mask = smask[0] == "xref"
            ext = doc.extract_image(xref)
            if ext and ext.get("ext") in ("jpeg", "jpg", "png") and not has_mask and ext.get("colorspace", 3) in (1, 3):
                return ext["image"], ("jpg" if ext["ext"] in ("jpeg", "jpg") else "png")
            pix = pymupdf.Pixmap(doc, xref)
            if has_mask:
                try:
                    mask = pymupdf.Pixmap(doc, int(smask[1].split()[0]))
                    pix = pymupdf.Pixmap(pix, mask)
                except Exception:
                    pass
            if pix.colorspace and pix.colorspace.n not in (1, 3):
                pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
            return pix.tobytes("png"), "png"
        except Exception:
            pass
    # rotated, clipped or inline image: render that part of the page
    pix = page.get_pixmap(clip=clip, dpi=200, alpha=False)
    return pix.tobytes("png"), "png"


# ---------------------------------------------------------------- page analysis

def analyse(page, ocr_textpage=None, ocr_page=None, want_images: bool = True, photo: bool = False) -> PageLayout:
    """Turn a page into layout items. For scanned pages pass the OCR textpage and its helper page.
    photo: the page is a camera photo; its dark edges and uneven light are not table lines."""
    doc = page.parent
    pw, ph = page.rect.width, page.rect.height
    M = page.rotation_matrix if page.rotation else pymupdf.Identity
    scanned = ocr_textpage is not None
    if scanned:
        spans = extract_spans(ocr_page, ocr_textpage, pymupdf.Identity)
        segs, boxes, dots = [], [], []
        segs = [] if photo else merge_segs(raster_segments(page, 200))
    else:
        spans = extract_spans(page, None, M)
        segs, boxes, dots = collect_shapes(page, M)
        segs = merge_segs(segs)
    spans = [s for s in spans if s.text.strip()]
    body_size = snap_sizes(spans) if scanned else None

    # links and underlines
    for ln in page.get_links():
        uri = ln.get("uri")
        if not uri:
            continue
        r = pymupdf.Rect(ln["from"]) * M
        for s in spans:
            if r.contains(pymupdf.Point((s.x0 + s.x1) / 2, (s.y0 + s.y1) / 2)):
                s.link = uri
    under_used = set()
    for i, sg in enumerate(segs):
        if sg.o != "h" or sg.width > 1.6:
            continue
        hits = [s for s in spans if s.base - 1 <= sg.pos <= s.base + 0.32 * s.size
                and min(s.x1, sg.b) - max(s.x0, sg.a) > 2]
        # an underline sits under text along its whole length (and not much beyond it)
        covered = sum(min(s.x1, sg.b) - max(s.x0, sg.a) for s in hits)
        if not hits or covered < 0.7 * (sg.b - sg.a):
            continue
        for s in hits:
            if sg.a <= s.x0 + 1 and s.x1 - 1 <= sg.b:
                s.underline = True
            else:   # underline covers only part of this span
                parts = split_span(s, sg.a, sg.b)
                k = spans.index(s)
                for p_ in parts:
                    p_.underline = p_.x0 >= sg.a - 1 and p_.x1 <= sg.b + 1
                spans[k:k + 1] = parts
        under_used.add(i)
    segs = [s for i, s in enumerate(segs) if i not in under_used]

    # page-sized background boxes are not shading
    boxes = [(r, c) for r, c in boxes if r.get_area() < 0.6 * pw * ph]
    tables, rest = find_tables(segs, boxes)

    # images
    images: list[Image] = []
    if want_images and not scanned:
        try:
            infos = page.get_image_info(xrefs=True)
        except Exception:
            infos = []
        for info in infos:
            got = _image_bytes(doc, page, info, M)
            if got:
                r = (pymupdf.Rect(info["bbox"]) * M) & pymupdf.Rect(0, 0, pw, ph)
                images.append(Image(pymupdf.Rect(r), got[0], got[1]))
    elif want_images and scanned:
        try:
            images = scan_pictures(ocr_page)
        except Exception:
            images = []
        if images:   # OCR reads noise inside photos: drop text that sits on a picture
            spans = [sp for sp in spans if not any(
                im.rect.contains(pymupdf.Point((sp.x0 + sp.x1) / 2, (sp.y0 + sp.y1) / 2)) for im in images)]

    # tables: drop frames (a single box around lots of other content) and boxes inside tables
    def inside(rect, t):
        return t.x0 - 1 <= rect.x0 and rect.x1 <= t.x1 + 1 and t.y0 - 1 <= rect.y0 and rect.y1 <= t.y1 + 1

    def centre(sp):
        return (sp.x0 + sp.x1) / 2, sp.base - 0.3 * sp.size

    keep = []
    for t in tables:
        trect = pymupdf.Rect(t.x0, t.y0, t.x1, t.y1)
        others = [o for o in tables if o is not t and inside(pymupdf.Rect(o.x0, o.y0, o.x1, o.y1), t)]
        imgs_in = [im for im in images if trect.contains(im.rect)]
        rows_in = {round(s.base) for s in spans if trect.contains(pymupdf.Point(*centre(s)))}
        if len(t.cells) == 1 and (others or imgs_in or len(rows_in) > 4):
            continue                        # a frame around content
        if others and len(t.cells) <= 2:
            continue
        keep.append(t)
    # nested tables: keep the inner ones only
    tables = [t for t in keep if not any(o is not t and inside(pymupdf.Rect(o.x0, o.y0, o.x1, o.y1), t)
                                         for o in keep)]
    # put each piece of text into the table cell under it (a text line may run across two tables)
    free_spans: list[Span] = []
    queue = list(spans)
    while queue:
        sp = queue.pop(0)
        cx, cy = centre(sp)
        host = next((t for t in tables if t.x0 - 1 <= cx <= t.x1 + 1 and t.y0 - 1 <= cy <= t.y1 + 1), None)
        if host is None:
            free_spans.append(sp)
            continue
        # text that runs across a column line belongs to two cells: cut it there
        cut = next((x for x in host.xs[1:-1] if sp.x0 + 1.5 < x < sp.x1 - 1.5), None)
        if cut is not None and _crosses_line(host, cut, sp):
            parts = split_span(sp, sp.x0 - 1, cut)
            if len(parts) > 1:
                queue[:0] = [replace(p, text=p.text.strip()) for p in parts if p.text.strip()]
                continue
        best = next((c for c in host.cells
                     if c.rect.x0 - 1 <= cx <= c.rect.x1 + 1 and c.rect.y0 - 1 <= cy <= c.rect.y1 + 1), None)
        if best is None:
            best = min(host.cells, key=lambda c: abs((c.rect.x0 + c.rect.x1) / 2 - cx)
                       + abs((c.rect.y0 + c.rect.y1) / 2 - cy))
        if body_size:
            sp.size = min(sp.size, body_size)
        best.lines.append(sp)
    for t in tables:
        for c in t.cells:
            c.lines = group_lines(c.lines) if c.lines else []
    free = group_lines(free_spans)
    all_lines = free + [ln for t in tables for c in t.cells for ln in c.lines]
    mark_ink(all_lines, page, M, force_all=scanned)
    _add_dot_bullets(free, dots)

    # leftover lines -> rules; shaded boxes
    rules = []
    for sg in rest:
        if sg.o == "h" and sg.b - sg.a >= 24:
            rules.append(Rule(sg.a, sg.b, sg.pos, sg.width, sg.color))
    shades = [(r, c) for r, c in boxes if r.width > 8 and r.height > 5
              and not any(t.x0 - 1 <= r.x0 and r.x1 <= t.x1 + 1 and t.y0 - 1 <= r.y0 and r.y1 <= t.y1 + 1
                          for t in tables)]
    for ln in free:
        cx, cy = (ln.x0 + ln.x1) / 2, (ln.y0 + ln.y1) / 2
        for r, c in sorted(shades, key=lambda x: x[0].get_area()):
            if r.contains(pymupdf.Point(cx, cy)) and r.x0 - 2 <= ln.x0 and ln.x1 <= r.x1 + 2:
                ln.shade = (r, c)
                break
    items = [*free, *tables, *images, *rules]
    return PageLayout(pw, ph, items, shades, scanned)


def scan_pictures(page, dpi: int = 36) -> list[Image]:
    """Colour photos/logos inside a scanned page (text and lines are grey, pictures are colourful)."""
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
    w, h, s, n = pix.width, pix.height, pix.samples, pix.n
    k = 72 / dpi
    mask = bytearray(w * h)
    for i in range(w * h):
        r, g, b = s[i * n], s[i * n + 1], s[i * n + 2]
        if max(r, g, b) - min(r, g, b) > 45:
            mask[i] = 1
    seen = bytearray(w * h)
    out = []
    for start in range(w * h):
        if not mask[start] or seen[start]:
            continue
        stack = [start]
        seen[start] = 1
        x0 = x1 = start % w
        y0 = y1 = start // w
        count = 0
        while stack:
            i = stack.pop()
            count += 1
            x, y = i % w, i // w
            x0, x1, y0, y1 = min(x0, x), max(x1, x), min(y0, y), max(y1, y)
            for dx in (-2, -1, 0, 1, 2):          # bridge small gaps inside a picture
                for dy in (-2, -1, 0, 1, 2):
                    xx, yy = x + dx, y + dy
                    if 0 <= xx < w and 0 <= yy < h:
                        j = yy * w + xx
                        if mask[j] and not seen[j]:
                            seen[j] = 1
                            stack.append(j)
        bw, bh = (x1 - x0 + 1) * k, (y1 - y0 + 1) * k
        if bw >= 18 and bh >= 18 and count >= 0.15 * (x1 - x0 + 1) * (y1 - y0 + 1):
            r = pymupdf.Rect((x0 - 1) * k, (y0 - 1) * k, (x1 + 2) * k, (y1 + 2) * k) & page.rect
            img = page.get_pixmap(dpi=200, clip=r, alpha=False)
            out.append(Image(r, img.tobytes("png"), "png"))
    return out


def snap_sizes(spans: list[Span]):
    """OCR box heights wobble from line to line: snap sizes to the few sizes the page really uses."""
    if len(spans) < 4:
        return None
    # weight by length: long runs of text give the steadiest reading
    weighted = sorted((s.size, len(s.text)) for s in spans)
    total = sum(w for _, w in weighted)
    acc, body = 0, weighted[-1][0]
    for v, w in weighted:
        acc += w
        if acc >= total / 2:
            body = v
            break
    heads = sorted(s.size for s in spans if s.size >= body * 1.6)
    centres = []
    for v in heads:
        if centres and v <= centres[-1][-1] * 1.25:
            centres[-1].append(v)
        else:
            centres.append([v])
    head_sizes = [statistics.median(c) for c in centres]
    for s in spans:
        if s.size >= body * 1.6 and head_sizes:
            s.size = min(head_sizes, key=lambda c: abs(c - s.size))
        else:
            s.size = body
        s.size = round(s.size * 2) / 2
    return round(body * 2) / 2


def _crosses_line(t: Table, x: float, sp: Span) -> bool:
    """Is there a drawn column border at x in the row where this span sits?"""
    cy = sp.base - 0.3 * sp.size
    for c in t.cells:
        if c.rect.y0 - 1 <= cy <= c.rect.y1 + 1 and (abs(c.rect.x0 - x) < 1.5 or abs(c.rect.x1 - x) < 1.5):
            return True
    return False


def _add_dot_bullets(lines: list[Line], dots):
    """Bullets drawn as small shapes become a '•' at the start of their line."""
    for r, color in dots:
        cy = (r.y0 + r.y1) / 2
        if abs(r.width - r.height) > 2.5:
            continue
        for ln in lines:
            if ln.y0 <= cy <= ln.y1 and 0 < ln.x0 - r.x1 <= 3.5 * ln.size:
                first = ln.segs[0].spans[0]
                ref = first
                dot = Span("•", r.x0, ref.y0, r.x1, ref.y1, ref.base, ref.size, ref.font, 0, int(color, 16))
                ln.segs.insert(0, Segment([dot]))
                break
