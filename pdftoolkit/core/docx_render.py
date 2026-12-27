"""Built-in Word (.docx) to PDF: no LibreOffice or Microsoft Word needed.

The document is turned into HTML/CSS that mirrors Word's formatting (styles, fonts, spacing, lists, tables,
pictures, tab-aligned text, page breaks) and laid out on pages with MuPDF's HTML engine.
"""
from __future__ import annotations

import html
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf
from lxml import etree

from . import report
from .pdfops import PdfError
from ..paths import unique_path

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
V = "urn:schemas-microsoft-com:vml"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
WPS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
NS = {"w": W, "r": R, "a": A, "wp": WP, "v": V, "mc": MC, "wps": WPS}
EMU = 12700          # EMUs per point


def w(tag):
    return f"{{{W}}}{tag}"


def _val(el, tag, attr="val"):
    if el is None:
        return None
    c = el.find(w(tag))
    if c is None:
        return None
    return c.get(w(attr))


def _on(el, tag):
    """Toggle properties (<w:b/>, <w:b w:val="0"/>): True, False or None when not set."""
    if el is None:
        return None
    c = el.find(w(tag))
    if c is None:
        return None
    v = c.get(w("val"))
    return v not in ("0", "false", "off")


def _tw(v, default=0.0):
    """twips -> points"""
    try:
        return int(float(v)) / 20
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- properties

@dataclass
class RunProps:
    font: str | None = None
    size: float | None = None
    bold: bool | None = None
    italic: bool | None = None
    underline: bool | None = None
    strike: bool | None = None
    color: str | None = None
    highlight: str | None = None
    vert: str | None = None
    caps: bool | None = None
    hidden: bool | None = None
    spacing: float | None = None

    def merged(self, other: "RunProps | None") -> "RunProps":
        if other is None:
            return self
        out = RunProps(**self.__dict__)
        for k, v in other.__dict__.items():
            if v is not None:
                setattr(out, k, v)
        return out


@dataclass
class ParaProps:
    align: str | None = None
    left: float | None = None
    right: float | None = None
    first: float | None = None          # positive = first line indent, negative = hanging
    before: float | None = None
    after: float | None = None
    line: float | None = None           # multiple (auto) or points
    line_rule: str | None = None        # auto | exact | atLeast
    shade: str | None = None
    borders: dict = field(default_factory=dict)
    tabs: list | None = None
    num: tuple | None = None            # (numId, ilvl)
    break_before: bool | None = None
    contextual: bool | None = None
    keep_lines: bool | None = None

    def merged(self, other: "ParaProps | None") -> "ParaProps":
        if other is None:
            return self
        out = ParaProps(**{k: (dict(v) if isinstance(v, dict) else v) for k, v in self.__dict__.items()})
        for k, v in other.__dict__.items():
            if k == "borders":
                out.borders.update(v)
            elif v is not None:
                setattr(out, k, v)
        return out


HIGHLIGHT = {"yellow": "#FFFF00", "green": "#00FF00", "cyan": "#00FFFF", "magenta": "#FF00FF", "blue": "#0000FF",
             "red": "#FF0000", "darkBlue": "#000080", "darkCyan": "#008080", "darkGreen": "#008000",
             "darkMagenta": "#800080", "darkRed": "#800000", "darkYellow": "#808000", "darkGray": "#808080",
             "lightGray": "#C0C0C0", "black": "#000000", "white": "#FFFFFF"}


def run_props(rpr) -> RunProps:
    p = RunProps()
    if rpr is None:
        return p
    f = rpr.find(w("rFonts"))
    if f is not None:
        p.font = f.get(w("ascii")) or f.get(w("hAnsi")) or f.get(w("cs"))
        if not p.font and f.get(w("asciiTheme")):
            p.font = "@" + f.get(w("asciiTheme"))
    sz = _val(rpr, "sz")
    if sz:
        p.size = int(sz) / 2
    p.bold = _on(rpr, "b")
    p.italic = _on(rpr, "i")
    u = _val(rpr, "u")
    if rpr.find(w("u")) is not None:
        p.underline = u not in ("none", "0", None) or u is None and False
        if u is None:
            p.underline = True
    p.strike = _on(rpr, "strike") or _on(rpr, "dstrike")
    c = _val(rpr, "color")
    if c and c != "auto" and re.fullmatch(r"[0-9A-Fa-f]{6}", c):
        p.color = "#" + c
    hl = _val(rpr, "highlight")
    if hl and hl != "none":
        p.highlight = HIGHLIGHT.get(hl)
    shd = rpr.find(w("shd"))
    if shd is not None and re.fullmatch(r"[0-9A-Fa-f]{6}", shd.get(w("fill")) or ""):
        p.highlight = "#" + shd.get(w("fill"))
    va = _val(rpr, "vertAlign")
    if va in ("superscript", "subscript"):
        p.vert = va
    p.caps = _on(rpr, "caps")
    p.hidden = _on(rpr, "vanish")
    sp = _val(rpr, "spacing")
    if sp:
        p.spacing = _tw(sp)
    return p


def para_props(ppr) -> ParaProps:
    p = ParaProps()
    if ppr is None:
        return p
    jc = _val(ppr, "jc")
    if jc:
        p.align = {"both": "justify", "distribute": "justify", "start": "left", "end": "right"}.get(jc, jc)
    ind = ppr.find(w("ind"))
    if ind is not None:
        left = ind.get(w("left")) or ind.get(w("start"))
        right = ind.get(w("right")) or ind.get(w("end"))
        if left is not None:
            p.left = _tw(left)
        if right is not None:
            p.right = _tw(right)
        if ind.get(w("hanging")) is not None:
            p.first = -_tw(ind.get(w("hanging")))
        elif ind.get(w("firstLine")) is not None:
            p.first = _tw(ind.get(w("firstLine")))
    sp = ppr.find(w("spacing"))
    if sp is not None:
        if sp.get(w("before")) is not None and sp.get(w("beforeAutospacing")) not in ("1", "true"):
            p.before = _tw(sp.get(w("before")))
        if sp.get(w("after")) is not None and sp.get(w("afterAutospacing")) not in ("1", "true"):
            p.after = _tw(sp.get(w("after")))
        if sp.get(w("line")) is not None:
            rule = sp.get(w("lineRule")) or "auto"
            p.line_rule = rule
            p.line = int(sp.get(w("line"))) / 240 if rule == "auto" else _tw(sp.get(w("line")))
    shd = ppr.find(w("shd"))
    if shd is not None and re.fullmatch(r"[0-9A-Fa-f]{6}", shd.get(w("fill")) or ""):
        p.shade = "#" + shd.get(w("fill"))
    bdr = ppr.find(w("pBdr"))
    if bdr is not None:
        for side in ("top", "left", "bottom", "right"):
            b = bdr.find(w(side))
            if b is not None:
                p.borders[side] = _border(b)
    tabs = ppr.find(w("tabs"))
    if tabs is not None:
        p.tabs = [(t.get(w("val")), _tw(t.get(w("pos"))), t.get(w("leader"))) for t in tabs.findall(w("tab"))]
    num = ppr.find(w("numPr"))
    if num is not None:
        nid = _val(num, "numId")
        if nid is not None:
            p.num = (nid, int(_val(num, "ilvl") or 0))
    p.break_before = _on(ppr, "pageBreakBefore")
    p.contextual = _on(ppr, "contextualSpacing")
    return p


def _border(b):
    """-> (width pt, colour, space pt) or None for no border"""
    val = b.get(w("val"))
    if val in (None, "nil", "none"):
        return None
    sz = int(b.get(w("sz")) or 4) / 8
    color = b.get(w("color")) or "000000"
    color = "#000000" if color == "auto" or not re.fullmatch(r"[0-9A-Fa-f]{6}", color) else "#" + color
    return (max(0.25, sz), color, int(b.get(w("space")) or 0))


# ---------------------------------------------------------------- the document model

class Docx:
    def __init__(self, path: str):
        try:
            self.zip = zipfile.ZipFile(path)
        except zipfile.BadZipFile:
            raise PdfError(f"“{Path(path).name}” is not a valid .docx file.")
        self.parser = etree.XMLParser(resolve_entities=False, huge_tree=True)
        self.doc = self._xml("word/document.xml")
        if self.doc is None:
            raise PdfError(f"“{Path(path).name}” has no document body.")
        self.rels = self._rels("word/_rels/document.xml.rels")
        self.theme_fonts = self._theme_fonts()
        self._styles()
        self._numbering()
        self.counters: dict = {}

    def _xml(self, name):
        try:
            return etree.fromstring(self.zip.read(name), self.parser)
        except KeyError:
            return None

    def _rels(self, name):
        x = self._xml(name)
        out = {}
        if x is not None:
            for r in x:
                out[r.get("Id")] = (r.get("Target"), r.get("TargetMode"))
        return out

    def _theme_fonts(self):
        out = {"minorHAnsi": "Calibri", "majorHAnsi": "Calibri Light"}
        t = self._xml("word/theme/theme1.xml")
        if t is not None:
            for kind, key in (("minorFont", "minor"), ("majorFont", "major")):
                el = t.find(f".//{{{A}}}{kind}/{{{A}}}latin")
                if el is not None and el.get("typeface"):
                    for suffix in ("HAnsi", "Ascii", "Bidi", "EastAsia"):
                        out[key + suffix] = el.get("typeface")
        return out

    def font_name(self, name):
        if name and name.startswith("@"):
            return self.theme_fonts.get(name[1:], "Calibri")
        return name

    def _styles(self):
        self.styles = {}
        self.default_para_style = None
        self.base_run = RunProps(font="Times New Roman", size=10)
        self.base_para = ParaProps(before=0, after=0, line=1.0, line_rule="auto", left=0, right=0, first=0,
                                   align="left")
        x = self._xml("word/styles.xml")
        if x is None:
            return
        dd = x.find(w("docDefaults"))
        if dd is not None:
            self.base_run = self.base_run.merged(run_props(dd.find(f"{w('rPrDefault')}/{w('rPr')}")))
            self.base_para = self.base_para.merged(para_props(dd.find(f"{w('pPrDefault')}/{w('pPr')}")))
        for s in x.findall(w("style")):
            sid = s.get(w("styleId"))
            self.styles[sid] = {
                "type": s.get(w("type")),
                "based": _val(s, "basedOn"),
                "p": para_props(s.find(w("pPr"))),
                "r": run_props(s.find(w("rPr"))),
                "tbl": s.find(w("tblPr")),
            }
            if s.get(w("type")) == "paragraph" and s.get(w("default")) in ("1", "true"):
                self.default_para_style = sid
        self._resolved = {}

    def style(self, sid):
        """(ParaProps, RunProps) of a style with everything it inherits."""
        if sid in self._resolved:
            return self._resolved[sid]
        key = sid
        chain = []
        seen = set()
        while sid and sid in self.styles and sid not in seen:
            seen.add(sid)
            chain.append(self.styles[sid])
            sid = self.styles[sid]["based"]
        p, r = ParaProps(), RunProps()
        for st in reversed(chain):
            p = p.merged(st["p"])
            r = r.merged(st["r"])
        self._resolved[key] = (p, r)
        return p, r

    def _numbering(self):
        self.nums, self.abstract = {}, {}
        x = self._xml("word/numbering.xml")
        if x is None:
            return
        for an in x.findall(w("abstractNum")):
            levels = {}
            for lvl in an.findall(w("lvl")):
                pic = lvl.find(w("lvlPicBulletId")) is not None
                levels[int(lvl.get(w("ilvl")))] = {
                    "fmt": _val(lvl, "numFmt") or "decimal",
                    "text": "\u25cf" if pic else (_val(lvl, "lvlText") or ""),
                    "pic": pic,
                    "start": int(_val(lvl, "start") or 1),
                    "p": para_props(lvl.find(w("pPr"))),
                    "r": run_props(lvl.find(w("rPr"))),
                }
            self.abstract[an.get(w("abstractNumId"))] = levels
        for n in x.findall(w("num")):
            self.nums[n.get(w("numId"))] = _val(n, "abstractNumId")

    def list_level(self, num):
        nid, ilvl = num
        levels = self.abstract.get(self.nums.get(nid), {})
        return levels.get(ilvl)

    def list_label(self, num) -> str:
        nid, ilvl = num
        lvl = self.list_level(num)
        if lvl is None:
            return ""
        key = self.nums.get(nid)
        counts = self.counters.setdefault(key, {})
        counts[ilvl] = counts.get(ilvl, lvl["start"] - 1) + 1
        for deeper in [k for k in counts if k > ilvl]:
            del counts[deeper]
        fmt = lvl["fmt"]
        if fmt == "bullet":
            t = lvl["text"] or "•"
            return {"\uf0b7": "•", "\uf0a7": "▪", "\uf0d8": "➢", "\uf0fc": "✓", "o": "◦", "\uf076": "❖"}.get(t, t)
        if fmt == "none":
            return ""

        def fmt_num(n, f):
            if f in ("lowerLetter", "upperLetter"):
                s = ""
                while n > 0:
                    n, rem = divmod(n - 1, 26)
                    s = chr(97 + rem) + s
                return s if f == "lowerLetter" else s.upper()
            if f in ("lowerRoman", "upperRoman"):
                vals = [(1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"),
                        (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")]
                s = ""
                for v_, r_ in vals:
                    while n >= v_:
                        s += r_
                        n -= v_
                return s if f == "lowerRoman" else s.upper()
            return str(n)

        levels = self.abstract.get(key, {})

        def repl(m):
            k = int(m.group(1)) - 1
            lv = levels.get(k, {"fmt": "decimal", "start": 1})
            return fmt_num(counts.get(k, lv["start"]), lv["fmt"])
        return re.sub(r"%(\d)", repl, lvl["text"])

    def image(self, rid) -> bytes | None:
        t = self.rels.get(rid)
        if not t or t[1] == "External":
            return None
        target = t[0].lstrip("/")
        name = target if target.startswith("word/") else "word/" + target
        try:
            return self.zip.read(name)
        except KeyError:
            return None


# ---------------------------------------------------------------- HTML writer

def _esc(t):
    return html.escape(t, quote=False)


def _css_border(b):
    if not b:
        return "none"
    return f"{b[0]:.2f}pt solid {b[1]}"


class HtmlWriter:
    def __init__(self, d: Docx, fonts: "FontBook"):
        self.d = d
        self.fonts = fonts
        self.images: dict[str, bytes] = {}
        self.margin_left = 72.0
        self.floating: list[str] = []      # anchored shapes/pictures met in the current paragraph

    # ---------------------------------------------- runs
    def run_html(self, r, rp: RunProps) -> str:
        parts = []
        for child in r:
            tag = etree.QName(child).localname
            if tag == "t":
                txt = child.text or ""
                if rp.caps:
                    txt = txt.upper()
                parts.append(_esc(txt).replace("  ", " &#160;"))
            elif tag == "tab":
                parts.append("\t")
            elif tag in ("br", "cr"):
                if child.get(w("type")) == "page":
                    parts.append("\f")
                elif child.get(w("type")) == "column":
                    parts.append("\v")
                else:
                    parts.append("<br/>")
            elif tag in ("noBreakHyphen",):
                parts.append("-")
            elif tag == "sym":
                ch = child.get(w("char")) or ""
                try:
                    c = chr(int(ch, 16))
                    parts.append({"\uf0b7": "•", "\uf0a7": "▪", "\uf0fc": "✓"}.get(c, _esc(c)))
                except ValueError:
                    pass
            elif tag == "AlternateContent":
                choice = child.find("mc:Choice", NS)
                if choice is not None:
                    inner = self.run_html(choice, rp)
                    if inner:
                        parts.append(inner)
            elif tag == "drawing" and child.find("wp:anchor", NS) is not None:
                block = self.anchored(child.find("wp:anchor", NS))
                if block:
                    self.floating.append(block)
            elif tag in ("drawing", "pict", "object"):
                parts.append(self.picture(child))
        text = "".join(parts)
        if not text or rp.hidden:
            return ""
        return self.wrap(text, rp)

    def wrap(self, text, rp: RunProps):
        css = []
        fam = self.fonts.family(self.d.font_name(rp.font) or "Calibri")
        css.append(f"font-family:{fam}")
        if rp.size:
            css.append(f"font-size:{rp.size:g}pt")
        if rp.bold:
            css.append("font-weight:bold")
        if rp.italic:
            css.append("font-style:italic")
        deco = []
        if rp.underline:
            deco.append("underline")
        if rp.strike:
            deco.append("line-through")
        if deco:
            css.append("text-decoration:" + " ".join(deco))
        if rp.color:
            css.append(f"color:{rp.color}")
        if rp.highlight:
            css.append(f"background-color:{rp.highlight}")
        if rp.vert:
            css.append("vertical-align:" + ("super" if rp.vert == "superscript" else "sub"))
            css.append(f"font-size:{(rp.size or 11) * 0.65:g}pt")
        return f'<span style="{";".join(css)}">{text}</span>'

    def picture(self, el) -> str:
        blip = el.find(".//a:blip", NS)
        rid = blip.get(f"{{{R}}}embed") if blip is not None else None
        if rid is None:
            im = el.find(".//v:imagedata", NS)
            rid = im.get(f"{{{R}}}id") if im is not None else None
        data = self.d.image(rid) if rid else None
        if not data:
            return ""
        ext = el.find(".//wp:extent", NS)
        if ext is not None:
            wpt, hpt = int(ext.get("cx")) / EMU, int(ext.get("cy")) / EMU
        else:
            try:
                pm = pymupdf.Pixmap(data)
                wpt, hpt = pm.width * 0.75, pm.height * 0.75
            except Exception:
                return ""
        # MuPDF can't show every picture format: turn odd ones (EMF/WMF/TIFF) into PNG when possible
        name = f"img{len(self.images)}"
        try:
            pm = pymupdf.Pixmap(data)
            if pm.alpha or pm.n > 3:
                pass
            data = pm.tobytes("png") if not data[:4] in (b"\x89PNG", b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xe1") \
                and not data[:3] == b"\xff\xd8\xff" else data
        except Exception:
            return ""
        ext_ = "png" if data[:4] == b"\x89PNG" else "jpg"
        self.images[f"{name}.{ext_}"] = data
        return f'<img src="{name}.{ext_}" style="width:{wpt:.2f}pt;height:{hpt:.2f}pt"/>'

    def anchored(self, anchor) -> str:
        """A floating shape, text box or picture: placed as its own block where it is anchored."""
        ext = anchor.find("wp:extent", NS)
        if ext is None:
            return ""
        wpt, hpt = int(ext.get("cx")) / EMU, int(ext.get("cy")) / EMU
        texts = anchor.findall(".//w:txbxContent", NS)
        blip = anchor.find(".//a:blip", NS)
        fill = None
        for sppr in anchor.iter(f"{{{WPS}}}spPr"):
            c = sppr.find("a:solidFill/a:srgbClr", NS)
            if c is not None:
                fill = "#" + c.get("val")
                break
        if anchor.find("wp:wrapNone", NS) is not None and not texts:
            return ""                     # decoration drawn over/behind text: leave it out
        x = 0.0
        ph = anchor.find("wp:positionH", NS)
        if ph is not None:
            off = ph.find("wp:posOffset", NS)
            if off is not None and off.text:
                x = int(off.text) / EMU
                if ph.get("relativeFrom") == "page":
                    x -= self.margin_left
        y = 0.0
        pv = anchor.find("wp:positionV", NS)
        if pv is not None and pv.get("relativeFrom") == "paragraph":
            off = pv.find("wp:posOffset", NS)
            if off is not None and off.text:
                y = max(0.0, int(off.text) / EMU)
        css = [f"margin-left:{max(0.0, x):.2f}pt", f"margin-top:{y:.2f}pt"]
        if fill:
            css.append(f"background-color:{fill}")
        if texts:
            body = anchor.find(".//wps:bodyPr", NS)
            ins = {}
            for k, d in (("lIns", 7.2), ("tIns", 3.6), ("rIns", 7.2), ("bIns", 3.6)):
                v = body.get(k) if body is not None else None
                ins[k] = int(v) / EMU if v else d
            inner_w = max(4.0, wpt - ins["lIns"] - ins["rIns"])
            inner = self.blocks(list(texts[0]), inner_w)
            css.append(f"width:{inner_w:.2f}pt")
            css.append(f"padding:{ins['tIns']:g}pt {ins['rIns']:g}pt {ins['bIns']:g}pt {ins['lIns']:g}pt")
            # the box keeps its height: a table row can have a fixed height in MuPDF, a div can't
            box_h = max(1.0, hpt - ins["tIns"] - ins["bIns"])
            return (f'<table style="border-collapse:collapse;{";".join(css[:2])}">'
                    f'<tr><td style="width:{inner_w:.2f}pt;height:{box_h:.2f}pt;vertical-align:top;'
                    f'padding:{ins["tIns"]:g}pt {ins["rIns"]:g}pt {ins["bIns"]:g}pt {ins["lIns"]:g}pt;'
                    f'{css[2] if fill else ""}">{inner}</td></tr></table>')
        if blip is not None:
            return f'<div style="{";".join(css)}">{self.picture(anchor.getparent())}</div>'
        if fill:
            return (f'<table style="border-collapse:collapse;{";".join(css[:2])}"><tr>'
                    f'<td style="width:{wpt:.2f}pt;height:{hpt:.2f}pt;background-color:{fill}"></td></tr></table>')
        return ""

    # ---------------------------------------------- paragraphs
    def para_style(self, p):
        ppr = p.find(w("pPr"))
        sid = _val(ppr, "pStyle") or self.d.default_para_style
        sp, sr = self.d.style(sid)
        pp, rp = self.d.base_para, self.d.base_run
        tstack = getattr(self, "table_styles", None)
        if tstack:                               # Word: defaults < table style < paragraph style
            tp, tr_ = tstack[-1]
            pp, rp = pp.merged(tp), rp.merged(tr_)
        pp = pp.merged(sp)
        rp = rp.merged(sr)
        own = para_props(ppr)
        num = own.num or pp.num
        if num and num[0] != "0":
            lvl = self.d.list_level(num)
            if lvl:
                pp = pp.merged(lvl["p"])
        pp = pp.merged(own)
        mark = run_props(ppr.find(w("rPr"))) if ppr is not None else None
        return sid, pp, rp, mark, (num if num and num[0] != "0" else None)

    def paragraph(self, p, prev_style=None, avail=None, next_style=None) -> tuple[str, str]:
        sid, pp, rp, mark, num = self.para_style(p)
        # runs
        pieces = []

        def walk(node, link=None):
            for child in node:
                tag = etree.QName(child).localname
                if tag == "r":
                    rrp = rp.merged(self._run_style(child)).merged(run_props(child.find(w("rPr"))))
                    h = self.run_html(child, rrp)
                    if h and link:
                        h = f'<a href="{html.escape(link)}">{h}</a>'
                    pieces.append((h, rrp))
                elif tag == "hyperlink":
                    rid = child.get(f"{{{R}}}id")
                    url = self.d.rels.get(rid, (None,))[0] if rid else None
                    walk(child, url or link)
                elif tag in ("smartTag", "ins", "fldSimple", "customXml", "sdt", "sdtContent"):
                    walk(child, link)
                elif tag == "del":
                    continue
        self.floating = []
        walk(p)
        floating, self.floating = "".join(self.floating), []
        sdt_runs = [x for x in pieces if x[0]]
        first_rp = sdt_runs[0][1] if sdt_runs else rp.merged(mark)
        size = first_rp.size or 11
        body = "".join(h for h, _ in pieces)
        label = ""
        if num:
            label = self.d.list_label(num)
            lvl = self.d.list_level(num)
            lrp = first_rp.merged(lvl["r"]) if lvl else first_rp
            if lvl and lvl["fmt"] == "bullet":
                lrp = RunProps(**lrp.__dict__)
                lrp.font = first_rp.font          # Symbol/Wingdings bullets are mapped to normal characters
                if lvl.get("pic"):                # picture bullets: a dot about the text's x-height
                    lrp.size = (first_rp.size or 11) * 0.75
            if label:
                label = self.wrap(_esc(label), lrp)

        page_break = "\f" in body or bool(pp.break_before)
        body = body.replace("\f", "")
        col_break = "\v" in body
        body = body.replace("\v", "")

        css = []
        left = pp.left or 0
        first = pp.first or 0
        before = pp.before or 0
        after = pp.after or 0
        if pp.contextual and prev_style == sid:
            before = 0
        if pp.contextual and next_style == sid:
            after = 0
        css.append(f"margin:{before:g}pt {max(0, pp.right or 0):g}pt {after:g}pt {max(0, left):g}pt")
        lh = self.line_height(pp, first_rp)
        css.append(f"line-height:{lh}")
        align = pp.align or "left"
        css.append("text-align:" + {"center": "center", "right": "right", "justify": "justify"}.get(align, "left"))
        if pp.shade:
            css.append(f"background-color:{pp.shade}")
        for side, b in pp.borders.items():
            if b:
                css.append(f"border-{side}:{_css_border(b)}")
                css.append(f"padding-{side}:{b[2]:g}pt")
        css.append(f"font-size:{size:g}pt")

        if "\t" in body or label:
            inner = self.tabbed(body, label, pp, left, first, avail, first_rp)
            if inner is not None:
                css[0] = f"margin:{before:g}pt 0pt {after:g}pt 0pt"
                return floating + f'<div style="{";".join(css)}">{inner}</div>', \
                    ("\f" if page_break else "") + (sid or "")
        if first:
            css.append(f"text-indent:{first:g}pt")
        body = body.replace("\t", " &#160; ")
        if not re.sub(r"<[^>]+>", "", body).strip() and "<img" not in body:
            # an empty paragraph still takes one line in Word
            body = self.wrap("&#160;", first_rp)
        out = floating + f'<p style="{";".join(css)}">{body}</p>' + ("\v" if col_break else "")
        return out, ("\f" if page_break else "") + (sid or "")

    def _run_style(self, r):
        rpr = r.find(w("rPr"))
        sid = _val(rpr, "rStyle")
        return self.d.style(sid)[1] if sid else None

    def line_height(self, pp: ParaProps, rp: RunProps) -> str:
        size = rp.size or 11
        natural = self.fonts.line_factor(self.d.font_name(rp.font) or "Calibri")
        if pp.line_rule == "exact" and pp.line:
            return f"{pp.line:g}pt"
        if pp.line_rule == "atLeast" and pp.line:
            return f"{max(pp.line, size * natural):g}pt"
        mult = pp.line or 1.0
        return f"{max(0.5, mult * natural):.3f}"

    def text_width(self, frag: str, rp: RunProps) -> float:
        plain = html.unescape(re.sub(r"<[^>]+>", "", frag))
        fam = self.fonts._entry(self.d.font_name(rp.font) or "Calibri") or {}
        path = fam.get("b" if rp.bold else "r") or fam.get("r")
        try:
            f = pymupdf.Font(fontfile=path) if path else pymupdf.Font("helv")
            return f.text_length(plain, fontsize=rp.size or 11)
        except Exception:
            return len(plain) * (rp.size or 11) * 0.5

    def tabbed(self, body, label, pp, left, first, avail, rp):
        """Lines with tab stops (e.g. 'Job title <tab> 2020 - 2023') and list items: a borderless table row
        whose cells sit where Word's tab stops put the text."""
        if avail is None or (len(body.split("<br/>")) > 1 and not label):
            return None
        right_edge = max(20.0, avail - max(0.0, pp.right or 0))
        start = max(0.0, left + first)
        stops = sorted((pos, kind) for kind, pos, _ in (pp.tabs or []) if kind not in ("clear", "bar"))
        segs = ([label] if label else []) + _split_tabs(body)
        anchors = [(start, "left")]
        x = start + (self.text_width(segs[0], rp) if segs[0] else 0)
        for i in range(1, len(segs)):
            stop = next(((pos, kind) for pos, kind in stops if pos > x + 0.5), None)
            if stop is None and x < left - 0.5:
                stop = (left, "left")           # hanging indent acts as a tab stop
            if stop is None:
                stop = ((int(x / 36) + 1) * 36.0, "left")
            if stop[0] > right_edge:
                stop = (right_edge, "right")
            anchors.append(stop)
            wtxt = self.text_width(segs[i], rp)
            x = stop[0] + (wtxt if stop[1] == "left" else 0 if stop[1] == "right" else wtxt / 2)
        # cell edges: left stops start a cell; right/centre stops end/centre it on the stop
        edges = []
        for i, (pos, kind) in enumerate(anchors):
            wtxt = self.text_width(segs[i], rp) + 1.5
            if kind == "right":
                edges.append((max(0.0, pos - wtxt), pos, "right"))
            elif kind in ("center", "centre"):
                edges.append((max(0.0, pos - wtxt / 2), pos + wtxt / 2, "center"))
            else:
                edges.append((pos, None, "left"))
        cells = []
        for i, (a, b, al) in enumerate(edges):
            nxt = edges[i + 1][0] if i + 1 < len(edges) else right_edge
            end = b if b is not None else nxt
            if b is not None and i + 1 < len(edges):
                end = max(b, nxt) if al != "right" else b
            cells.append([a, max(a + 2, min(end, right_edge) if al != "right" else end), al, segs[i]])
        # make the cells continuous from the margin
        tds = []
        cursor = 0.0
        for a, b, al, seg in cells:
            if a > cursor + 0.2:
                tds.append(f'<td style="width:{a - cursor:.2f}pt"></td>')
                cursor = a
            width = max(2.0, b - cursor)
            tds.append(f'<td style="width:{width:.2f}pt;text-align:{al};vertical-align:top">{seg or "&#160;"}</td>')
            cursor += width
        if cursor < right_edge - 0.5:
            tds.append(f'<td style="width:{right_edge - cursor:.2f}pt"></td>')
        return (f'<table style="border-collapse:collapse;margin:0;width:{max(cursor, right_edge):.2f}pt">'
                f'<tr>{"".join(tds)}</tr></table>')

    # ---------------------------------------------- tables
    def table(self, t, avail) -> str:
        tblpr = t.find(w("tblPr"))
        sid = _val(tblpr, "tblStyle")
        style_pr = self.d.styles.get(sid, {}).get("tbl") if sid else None
        grid = [_tw(g.get(w("w"))) for g in t.findall(f"{w('tblGrid')}/{w('gridCol')}")]
        borders = {}
        for src in (style_pr, tblpr):
            b = src.find(w("tblBorders")) if src is not None else None
            if b is not None:
                for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
                    e = b.find(w(side))
                    if e is not None:
                        borders[side] = _border(e)
        mar = {"top": 0.0, "left": 5.4, "bottom": 0.0, "right": 5.4}
        for src in (style_pr, tblpr):
            m = src.find(w("tblCellMar")) if src is not None else None
            if m is not None:
                for side in mar:
                    e = m.find(w(side)) if m.find(w(side)) is not None else m.find(
                        w({"left": "start", "right": "end"}.get(side, side)))
                    if e is not None and e.get(w("type")) in (None, "dxa"):
                        mar[side] = _tw(e.get(w("w")))
        ind = 0.0
        ti = tblpr.find(w("tblInd")) if tblpr is not None else None
        if ti is not None and ti.get(w("type")) in (None, "dxa"):
            ind = _tw(ti.get(w("w")))
        jc = _val(tblpr, "jc")
        rows = t.findall(w("tr"))
        # vertical merges: count rowspans
        layout = []
        for tr in rows:
            col = 0
            cells = []
            gb = tr.find(f"{w('trPr')}/{w('gridBefore')}")
            if gb is not None:
                col += int(gb.get(w("val")) or 0)
            for tc in tr.findall(w("tc")):
                tcpr = tc.find(w("tcPr"))
                span = int(_val(tcpr, "gridSpan") or 1)
                vm = tcpr.find(w("vMerge")) if tcpr is not None else None
                vstate = None if vm is None else (vm.get(w("val")) or "continue")
                cells.append({"tc": tc, "col": col, "span": span, "v": vstate, "rows": 1})
                col += span
            layout.append(cells)
        for ri, cells in enumerate(layout):
            for c in cells:
                if c["v"] == "restart":
                    k = ri + 1
                    while k < len(layout):
                        below = next((x for x in layout[k] if x["col"] == c["col"]), None)
                        if below is None or below["v"] != "continue":
                            break
                        c["rows"] += 1
                        k += 1
        total = sum(grid) or avail
        out = [f'<table style="border-collapse:collapse;width:{total:.2f}pt;'
               f'{"margin-left:auto;margin-right:auto;" if jc == "center" else f"margin-left:{ind - mar["left"]:.2f}pt;"}">']
        nrows = len(rows)
        for ri, (tr, cells) in enumerate(zip(rows, layout)):
            trpr = tr.find(w("trPr"))
            h = trpr.find(w("trHeight")) if trpr is not None else None
            hcss = ""
            if h is not None and h.get(w("val")):
                hcss = f'height:{_tw(h.get(w("val"))):.2f}pt'
            out.append(f'<tr style="{hcss}">')
            for c in cells:
                if c["v"] == "continue":
                    continue
                tc = c["tc"]
                tcpr = tc.find(w("tcPr"))
                wd = sum(grid[c["col"]:c["col"] + c["span"]]) if grid else total / max(1, len(cells))
                css = [f"width:{wd:.2f}pt"]
                cm = dict(mar)
                m = tcpr.find(w("tcMar")) if tcpr is not None else None
                if m is not None:
                    for side in cm:
                        e = m.find(w(side))
                        if e is not None and e.get(w("type")) in (None, "dxa"):
                            cm[side] = _tw(e.get(w("w")))
                css.append(f"padding:{cm['top']:g}pt {cm['right']:g}pt {cm['bottom']:g}pt {cm['left']:g}pt")
                # borders: cell's own, else table outer/inner
                own = {}
                b = tcpr.find(w("tcBorders")) if tcpr is not None else None
                if b is not None:
                    for side in ("top", "left", "bottom", "right"):
                        e = b.find(w(side)) if b.find(w(side)) is not None else b.find(
                            w({"left": "start", "right": "end"}.get(side, side)))
                        if e is not None:
                            own[side] = _border(e)
                last_row = ri + c["rows"] >= nrows
                defaults = {
                    "top": borders.get("top") if ri == 0 else borders.get("insideH"),
                    "bottom": borders.get("bottom") if last_row else borders.get("insideH"),
                    "left": borders.get("left") if c["col"] == 0 else borders.get("insideV"),
                    "right": borders.get("right") if c["col"] + c["span"] >= len(grid) else borders.get("insideV"),
                }
                for side in ("top", "right", "bottom", "left"):
                    bb = own[side] if side in own else defaults[side]
                    css.append(f"border-{side}:{_css_border(bb)}")
                shd = tcpr.find(w("shd")) if tcpr is not None else None
                if shd is not None and re.fullmatch(r"[0-9A-Fa-f]{6}", shd.get(w("fill")) or ""):
                    css.append(f"background-color:#{shd.get(w('fill'))}")
                va = _val(tcpr, "vAlign")
                css.append("vertical-align:" + {"center": "middle", "bottom": "bottom"}.get(va or "", "top"))
                attrs = ""
                if c["span"] > 1:
                    attrs += f' colspan="{c["span"]}"'
                if c["rows"] > 1:
                    attrs += f' rowspan="{c["rows"]}"'
                if not hasattr(self, "table_styles"):
                    self.table_styles = []
                self.table_styles.append(self.d.style(sid) if sid else (ParaProps(), RunProps()))
                try:
                    inner = self.blocks(list(tc), max(4.0, wd - cm["left"] - cm["right"]))
                finally:
                    self.table_styles.pop()
                out.append(f'<td{attrs} style="{";".join(css)}">{inner}</td>')
            out.append("</tr>")
        out.append("</table>")
        return "".join(out)

    # ---------------------------------------------- body
    def blocks(self, elements, avail) -> str:
        out = []
        prev = None
        for i, el in enumerate(elements):
            tag = etree.QName(el).localname
            if tag == "p":
                nxt = elements[i + 1] if i + 1 < len(elements) else None
                next_sid = None
                if nxt is not None and etree.QName(nxt).localname == "p":
                    next_sid = _val(nxt.find(w("pPr")), "pStyle") or self.d.default_para_style
                h, sid = self.paragraph(el, prev, avail, next_sid)
                if sid.startswith("\f"):
                    out.append("\f")
                    sid = sid[1:]
                out.append(h)
                prev = sid
            elif tag == "tbl":
                out.append(self.table(el, avail))
                prev = None
            elif tag in ("sdt", "customXml"):
                content = el.find(w("sdtContent")) if tag == "sdt" else el
                if content is not None:
                    out.append(self.blocks(list(content), avail))
        return "".join(out)


def _split_tabs(body: str) -> list[str]:
    """Split HTML at tab characters, closing tags open at a tab and reopening them after it
    (a run like <span italic>TAB July</span> keeps its italics)."""
    segs, cur, stack = [], [], []
    for tok in re.split(r"(<[^>]+>|\t)", body):
        if not tok:
            continue
        if tok == "\t":
            segs.append("".join(cur) + "".join(f"</{t[1]}>" for t in reversed(stack)))
            cur = [t[0] for t in stack]
        elif tok.startswith("</"):
            if stack:
                stack.pop()
            cur.append(tok)
        elif tok.startswith("<") and not tok.endswith("/>") and not tok.startswith("<!"):
            name = re.match(r"<([A-Za-z0-9]+)", tok)
            if name and name.group(1).lower() not in ("br", "img", "hr"):
                stack.append((tok, name.group(1)))
            cur.append(tok)
        else:
            cur.append(tok)
    segs.append("".join(cur))
    return segs


# ---------------------------------------------------------------- fonts

class FontBook:
    """Real Windows fonts for the HTML engine (falls back to MuPDF's built-in ones)."""

    def __init__(self):
        from .word import installed_fonts
        self.installed = installed_fonts()
        self.used: dict[str, dict] = {}
        self.archive = pymupdf.Archive()
        self._dirs = set()

    def _entry(self, name):
        key = name.lower().replace(" ", "")
        fam = self.installed.get(key)
        if fam is None:
            subs = {"calibri": "carlito", "cambria": "caladea", "calibrilight": "calibri", "aptos": "calibri",
                    "helvetica": "arial", "helveticaneue": "arial", "timesroman": "timesnewroman",
                    "times": "timesnewroman", "segoe": "segoeui"}
            alt = subs.get(key)
            fam = self.installed.get(alt) if alt else None
            if fam is None:
                fam = self.installed.get("arial") if "serif" not in key and "times" not in key else \
                    self.installed.get("timesnewroman")
        return fam

    def family(self, name: str) -> str:
        css_name = re.sub(r"[^A-Za-z0-9]", "", name) or "Body"
        if css_name not in self.used:
            fam = self._entry(name) or {}
            self.used[css_name] = fam
            for p in fam.values():
                if isinstance(p, str) and p.lower().endswith((".ttf", ".otf", ".ttc")):
                    d = str(Path(p).parent)
                    if d not in self._dirs:
                        self._dirs.add(d)
                        self.archive.add(d)
        return css_name

    def line_factor(self, name: str) -> float:
        """Word's single line height for a font, as a multiple of its size."""
        fam = self._entry(name) or {}
        path = fam.get("r")
        try:
            f = pymupdf.Font(fontfile=path) if path else pymupdf.Font("helv")
            asc, desc = f.ascender, f.descender
            h = asc - desc
            return max(1.0, min(1.6, h if h > 0.8 else 1.15))
        except Exception:
            return 1.15

    def css(self) -> str:
        rules = []
        for css_name, fam in self.used.items():
            for style, weight, fstyle in (("r", "normal", "normal"), ("b", "bold", "normal"),
                                          ("i", "normal", "italic"), ("bi", "bold", "italic")):
                p = fam.get(style)
                if isinstance(p, str) and p.lower().endswith((".ttf", ".otf", ".ttc")):
                    rules.append(f"@font-face{{font-family:{css_name};src:url({Path(p).name});"
                                 f"font-weight:{weight};font-style:{fstyle}}}")
        return "\n".join(rules)


# ---------------------------------------------------------------- pages

@dataclass
class Section:
    els: list
    pw: float
    ph: float
    margins: tuple            # left, top, right, bottom
    kind: str                 # nextPage | continuous | evenPage | oddPage
    cols: list                # [(x offset from left margin, width)]


def _sections(d: Docx) -> list[Section]:
    body = d.doc.find(w("body"))
    out, cur = [], []

    def make(els, sect):
        pw, ph = 612.0, 792.0
        m = [72.0, 72.0, 72.0, 72.0]
        kind = "nextPage"
        if sect is not None:
            sz = sect.find(w("pgSz"))
            if sz is not None:
                pw, ph = _tw(sz.get(w("w")), 612.0), _tw(sz.get(w("h")), 792.0)
                if sz.get(w("orient")) == "landscape" and pw < ph:
                    pw, ph = ph, pw
            mg = sect.find(w("pgMar"))
            if mg is not None:
                m = [_tw(mg.get(w("left")), 72), abs(_tw(mg.get(w("top")), 72)),
                     _tw(mg.get(w("right")), 72), abs(_tw(mg.get(w("bottom")), 72))]
            kind = _val(sect, "type") or "nextPage"
        avail = max(20.0, pw - m[0] - m[2])
        cols = [(0.0, avail)]
        ce = sect.find(w("cols")) if sect is not None else None
        if ce is not None:
            own = ce.findall(w("col"))
            if own and ce.get(w("equalWidth")) in ("0", "false"):
                x, cols = 0.0, []
                for c in own:
                    cw = _tw(c.get(w("w")))
                    cols.append((x, cw))
                    x += cw + _tw(c.get(w("space")))
            else:
                n = int(ce.get(w("num")) or 1)
                if n > 1:
                    gap = _tw(ce.get(w("space")), 36.0)
                    cw = (avail - gap * (n - 1)) / n
                    cols = [(i * (cw + gap), cw) for i in range(n)]
        return Section(els, pw, ph, tuple(m), kind, cols)

    for el in body:
        tag = etree.QName(el).localname
        if tag == "sectPr":
            continue
        cur.append(el)
        if tag == "p":
            sp = el.find(f"{w('pPr')}/{w('sectPr')}")
            if sp is not None:
                out.append(make(cur, sp))
                cur = []
    final = body.find(w("sectPr"))
    if cur or not out:
        out.append(make(cur, final))
    return out


def _has_content(chunk: str) -> bool:
    return bool(re.sub(r"<[^>]+>|&#160;|\s", "", chunk)) or "<img" in chunk or "background-color" in chunk


class _Pages:
    """Pours HTML stories onto pages, keeping a vertical cursor so continuous sections share a page."""

    def __init__(self):
        import io
        self.buf = io.BytesIO()
        self.writer = pymupdf.DocumentWriter(self.buf)
        self.dev = None
        self.size = None
        self.y = 0.0
        self.count = 0

    def new_page(self, sec: Section):
        if self.dev is not None:
            self.writer.end_page()
        self.size = (sec.pw, sec.ph)
        self.dev = self.writer.begin_page(pymupdf.Rect(0, 0, sec.pw, sec.ph))
        self.y = sec.margins[1]
        self.count += 1

    def pour_columns(self, makers, sec: Section):
        """Content split by explicit column breaks: each piece starts the next column."""
        ml, mt, mr, mb = sec.margins
        bottom = sec.ph - mb
        cols = sec.cols
        for row in range(0, len(makers), len(cols)):
            group = makers[row:row + len(cols)]
            if self.dev is None:
                self.new_page(sec)
            needed = []
            for mk, (x, cw) in zip(group, cols):
                st = mk()
                more, filled = st.place(pymupdf.Rect(0, 0, cw, 10000))
                needed.append(pymupdf.Rect(filled).y1)
            h = max(needed) + 0.5
            if self.y + h > bottom and self.y > mt + 1:
                self.writer.end_page()
                self.new_page(sec)
            for mk, (x, cw) in zip(group, cols):
                st = mk()
                st.place(pymupdf.Rect(ml + x, self.y, ml + x + cw, self.y + max(h, 1)))
                st.draw(self.dev)
            self.y += h

    def pour(self, make_story, sec: Section):
        ml, mt, mr, mb = sec.margins
        bottom = sec.ph - mb
        story = make_story()
        guard = 0
        while guard < 3000:
            guard += 1
            if self.dev is None or self.y > bottom - 4:
                self.new_page(sec)
            cols = sec.cols
            height = bottom - self.y
            if len(cols) > 1:
                height = self._balanced(make_story, sec, height)
                story = make_story() if guard == 1 else story
            lowest = self.y
            more = True
            for x, cw in cols:
                rect = pymupdf.Rect(ml + x, self.y, ml + x + cw, self.y + height)
                more, filled = story.place(rect)
                story.draw(self.dev)
                lowest = max(lowest, pymupdf.Rect(filled).y1)
                if not more:
                    break
            if not more:
                self.y = lowest
                return
            self.dev = None if False else self.dev
            self.writer.end_page()
            self.dev = None

    def _balanced(self, make_story, sec, height):
        """Shortest column height that still holds all of the text (Word balances columns that end mid-page)."""
        ml = sec.margins[0]

        def fits(h):
            st = make_story()
            for x, cw in sec.cols:
                more, _ = st.place(pymupdf.Rect(ml + x, 0, ml + x + cw, h))
                if not more:
                    return True
            return False
        if not fits(height):
            return height
        lo, hi = 1.0, height
        for _ in range(14):
            mid = (lo + hi) / 2
            if fits(mid):
                hi = mid
            else:
                lo = mid
        return hi + 0.5

    def finish(self) -> pymupdf.Document:
        if self.dev is not None:
            self.writer.end_page()
        self.writer.close()
        return pymupdf.open("pdf", self.buf.getvalue())


def render(file: str, out: str | None = None, progress=None) -> pymupdf.Document:
    """Lay a .docx out as PDF pages. Saves to `out` when given; returns the PDF document."""
    d = Docx(file)
    fonts = FontBook()
    hw = HtmlWriter(d, fonts)
    pages = _Pages()
    sections = _sections(d)
    for si, sec in enumerate(sections):
        report(progress, 5 + 85 * si / max(1, len(sections)), "Laying out pages")
        hw.margin_left = sec.margins[0]
        body = hw.blocks(sec.els, min(cw for _, cw in sec.cols))
        if pages.dev is not None and (sec.kind != "continuous" or pages.size != (sec.pw, sec.ph)):
            pages.writer.end_page()
            pages.dev = None
        chunks = body.split("\f")                # hard page breaks
        for ci, chunk in enumerate(chunks):
            if ci > 0 and pages.dev is not None:
                pages.writer.end_page()
                pages.dev = None
            if not _has_content(chunk):
                continue
            css = fonts.css() + "\nbody{margin:0;padding:0}\np{margin:0;orphans:1;widows:1}" \
                                "\ntable{border-spacing:0}\ntd{padding:0}\nimg{display:inline}"

            def make_story(chunk=chunk, css=css):
                arch = pymupdf.Archive(fonts.archive) if fonts._dirs else pymupdf.Archive()
                for name, data in hw.images.items():
                    arch.add((data, name))
                return pymupdf.Story(html=f"<body>{chunk}</body>", user_css=css, archive=arch)
            if "\v" in chunk and len(sec.cols) > 1:
                pages.pour_columns([lambda c=c: make_story(c) for c in chunk.split("\v")], sec)
            else:
                pages.pour(lambda c=chunk.replace("\v", ""): make_story(c), sec)
    if pages.count == 0:
        pages.new_page(sections[-1])
    pdf = pages.finish()
    if out:
        pdf.save(out, garbage=3, deflate=True)
    return pdf


def docx_to_pdf(file: str, out_dir: str, progress=None) -> str:
    src = Path(file)
    if src.suffix.lower() not in (".docx", ".docm", ".dotx"):
        raise PdfError(f"“{src.name}”: the built-in converter reads .docx files. "
                       f"For {src.suffix} files install LibreOffice (free), then set it in Settings.")
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    target = unique_path(Path(out_dir) / (src.stem + ".pdf"))
    report(progress, 2, f"Reading {src.name}")
    render(file, target, progress)
    report(progress, 100, "Done")
    return target


# ---------------------------------------------------------------- previews

WORD_PREVIEW_EXT = (".docx", ".docm", ".dotx")
_PREVIEWS: dict = {}


def preview_doc(path: str) -> pymupdf.Document | None:
    """The pages of a Word file, laid out by the built-in engine, for showing in the app.
    Cached per file version, so the list thumbnail and the page grid render it only once."""
    p = Path(path)
    if p.suffix.lower() not in WORD_PREVIEW_EXT:
        return None
    try:
        st = p.stat()
        key = (str(p), st.st_mtime_ns, st.st_size)
        data = _PREVIEWS.get(key)
        if data is None:
            doc = render(str(p))
            data = doc.tobytes()
            doc.close()
            if len(_PREVIEWS) >= 6:
                _PREVIEWS.pop(next(iter(_PREVIEWS)))
            _PREVIEWS[key] = data
        return pymupdf.open("pdf", data)
    except Exception:
        return None
