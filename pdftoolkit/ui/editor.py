"""PDF editor: edit or add text, images, drawings, highlights, shapes, signatures, white-out, page tools."""
from __future__ import annotations

import re
from pathlib import Path

import pymupdf
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QImage, QKeySequence, QPainter, QPainterPath, QPen, QPixmap,
                           QShortcut, QTextOption)
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFrame, QHBoxLayout, QLineEdit, QListView, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QStackedWidget,
                               QVBoxLayout, QWidget)

from ..core.pdfops import PdfError, open_pdf, parse_pages
from ..paths import app_dir
from . import icons, theme
from .widgets import DropZone, ElidedLabel, Segmented, button, hline, label, pick_files
from .worker import JobFailed, run_blocking

TOOLS = [  # key, label, icon, hint shown in the status line
    ("select", "Select", "cursor", "Click a picture to move or resize it, or click a drawing, highlight or shape and "
                                   "press Delete to remove it."),
    ("edit_text", "Edit text", "text-cursor", "Click any text on the page to change it."),
    ("add_text", "Add text", "text-plus", "Click where the new text should go, then drag it into place."),
    ("image", "Image", "image", "Click to add a picture, then drag it into place and pull a corner to resize."),
    ("draw", "Draw", "pen", "Drag to draw."),
    ("highlight", "Highlight", "highlight", "Drag over text to highlight it."),
    ("shape", "Shape", "square", "Drag to draw a rectangle."),
    ("sign", "Sign", "sign", "Click to add your signature, then drag it into place and pull a corner to resize."),
    ("whiteout", "White-out", "eraser", "Drag over anything to cover and remove it."),
]
SWATCHES = ["#1B1F27", "#6B7280", "#D13B34", "#2F6FDB", "#1F8A57", "#FFFFFF"]
PLACING_HINT = "Drag to move, pull a corner to resize. Press Enter or click outside to place it, Esc to cancel."
SIGN_HINT = ("Drag to move, pull a corner to resize. Choose the pages on the right, then press Enter or click "
             "outside to sign.")
EDITING_HINT = ("Type to change the text. Font, size, Bold, Italic and colour on the right apply to it. "
                "Enter or a click outside keeps it, Esc cancels.")
HANDLE = 7          # corner handle size on screen (px)
FONT_DIR = app_dir() / "assets" / "fonts"
ORIGINAL = "__original__"   # font family: the font the edited text already uses
# fonts that can be written into any PDF: the 14 standard PDF fonts, plus the bundled Poppins and Inter
# family -> (font shown on screen, {"" | "b" | "i" | "bi": PDF font name, or a .ttf in assets/fonts})
FAMILIES = {
    "Helvetica": ("Arial", {"": "helv", "b": "hebo", "i": "heit", "bi": "hebi"}),
    "Times": ("Times New Roman", {"": "tiro", "b": "tibo", "i": "tiit", "bi": "tibi"}),
    "Courier": ("Courier New", {"": "cour", "b": "cobo", "i": "coit", "bi": "cobi"}),
    "Poppins": ("Poppins", {"": "Poppins-Regular.ttf", "b": "Poppins-Bold.ttf"}),
    "Inter": ("Inter", {"": "Inter.ttf"}),
}
_FONT_CACHE: dict = {}


def _measure_font(name: str, file: str | None, buffer: bytes | None) -> pymupdf.Font:
    key = (name, file, hash(buffer) if buffer is not None else None)
    if key not in _FONT_CACHE:
        _FONT_CACHE[key] = (pymupdf.Font(fontbuffer=buffer) if buffer is not None else
                            pymupdf.Font(fontfile=file) if file else pymupdf.Font(name))
    return _FONT_CACHE[key]


class OriginalFont:
    """The font a piece of text on the page already uses, when it can write new text too (its embedded copy
    maps characters to glyphs and has every character needed)."""

    def __init__(self, xref: int, buffer: bytes, font: pymupdf.Font, sample: str):
        self.xref, self.buffer, self.font = xref, buffer, font
        self.alias = f"Orig{xref}"
        self.ok = self.can_write(sample)          # a font without a usable character map fails here

    def can_write(self, text: str) -> bool:
        try:
            return all(self.font.has_glyph(ord(c)) for c in text if not c.isspace())
        except Exception:
            return False

    @staticmethod
    def find(page, span) -> "OriginalFont | None":
        def norm(n):            # "ABCDEF+Poppins Bold" and "Poppins-Bold" are the same font
            return re.sub(r"[\s_-]", "", n.split("+", 1)[-1]).lower()
        name = norm(span.get("font", ""))
        try:
            for xref, ext, _typ, base, *_ in page.get_fonts(full=True):
                if norm(base) != name or ext not in ("ttf", "otf", "cff"):
                    continue
                buf = page.parent.extract_font(xref)[-1]
                if not buf:
                    continue
                f = OriginalFont(xref, buf, pymupdf.Font(fontbuffer=buf), span.get("text", ""))
                return f if f.ok else None
        except Exception:
            return None
        return None


class TextStyle:
    """Font, size, weight, slant and colour of a piece of text, and how to write it into a PDF."""

    def __init__(self, family="Helvetica", size=12.0, bold=False, italic=False, color=SWATCHES[0],
                 original: OriginalFont | None = None, fallback="Helvetica", orig_bold=False, orig_italic=False,
                 orig_name=""):
        self.family, self.size, self.bold, self.italic, self.color = family, float(size), bold, italic, color
        self.original, self.fallback = original, fallback
        self.orig_bold, self.orig_italic, self.orig_name = orig_bold, orig_italic, orig_name

    def copy(self) -> "TextStyle":
        return TextStyle(self.family, self.size, self.bold, self.italic, self.color, self.original, self.fallback,
                         self.orig_bold, self.orig_italic, self.orig_name)

    def uses_original(self) -> bool:
        return (self.family == ORIGINAL and self.original is not None and self.bold == self.orig_bold
                and self.italic == self.orig_italic)

    def base_family(self) -> str:
        return self.family if self.family in FAMILIES else self.fallback

    def supports(self) -> tuple[bool, bool]:
        """Whether Bold and Italic make a difference in this family."""
        if self.family == ORIGINAL:
            return True, True
        styles = FAMILIES[self.base_family()][1]
        return "b" in styles, "i" in styles

    def pdf_font(self, text: str = "") -> tuple[str, str | None, bytes | None]:
        """(font name, font file, font data) for page.insert_text."""
        if self.uses_original() and (not text or self.original.can_write(text)):
            return self.original.alias, None, self.original.buffer
        styles = FAMILIES[self.base_family()][1]
        key = ("b" if self.bold else "") + ("i" if self.italic else "")
        v = styles.get(key) or styles.get("b" if self.bold else "") or styles[""]
        if v.endswith(".ttf"):
            return Path(v).stem.replace("-", ""), str(FONT_DIR / v), None
        return v, None, None

    def font(self, text: str = "") -> pymupdf.Font:
        return _measure_font(*self.pdf_font(text))

    def qfont(self, zoom: float) -> QFont:
        if self.family == ORIGINAL:
            fam = self.orig_name if self.orig_name in QFontDatabase.families() else FAMILIES[self.fallback][0]
        else:
            fam = FAMILIES[self.family][0]
        f = QFont(fam)
        f.setPixelSize(max(4, round(self.size * zoom)))
        f.setBold(self.bold)
        f.setItalic(self.italic)
        f.setHintingPreference(QFont.PreferNoHinting)
        return f

    @staticmethod
    def of_span(page, span) -> "TextStyle":
        """The style of text already on the page; keeps its own font when that font can be reused."""
        name = span.get("font", "").split("+", 1)[-1]
        low = name.lower()
        flags = span.get("flags", 0)
        bold = bool(flags & 16) or any(w in low for w in ("bold", "black", "heavy", "semibold", "demi"))
        italic = bool(flags & 2) or "italic" in low or "oblique" in low
        mono = bool(flags & 8) or any(w in low for w in ("courier", "mono", "consol"))
        serif = (bool(flags & 4) or any(w in low for w in ("times", "georgia", "cambria", "garamond", "serif",
                                                            "roman", "minion")))
        serif = serif and "sans" not in low
        if _unnamed(name):
            # a font with no usable name (e.g. Type 3): judge by its look instead
            serif, bold = guess_look(page, span)
            italic = italic or False
        fallback = ("Courier" if mono else "Poppins" if "poppins" in low else "Times" if serif else "Helvetica")
        original = OriginalFont.find(page, span)
        family_name = re.split(r"[-,]", name)[0]
        family_name = re.sub(r"(PSMT|PS|MT)$", "", family_name)
        return TextStyle(ORIGINAL if original else fallback, span.get("size", 12), bold, italic,
                         hex_from_int(span.get("color", 0)), original, fallback, bold, italic, family_name)


def _ink(page, rect: pymupdf.Rect) -> float:
    """How dark an area is on average (0 = white, 1 = solid ink)."""
    if rect.is_empty:
        return 0.0
    pix = page.get_pixmap(matrix=pymupdf.Matrix(4, 4), clip=rect, colorspace=pymupdf.csGRAY, alpha=False)
    data = pix.samples
    return (255 * len(data) - sum(data)) / (255 * max(1, len(data)))


def _span_band(span) -> pymupdf.Rect:
    """The area between baseline and about cap height across a span's letters (no outer spaces)."""
    t, size = span["text"], span.get("size", 12)
    o, bbox = pymupdf.Point(span["origin"]), pymupdf.Rect(span["bbox"])
    lead = len(t) - len(t.lstrip())
    trail = len(t) - len(t.rstrip())
    x0 = o.x + (pymupdf.get_text_length(t[:lead], "helv", size) if lead else 0)
    x1 = bbox.x1 - (pymupdf.get_text_length(t[-trail:], "helv", size) if trail else 0)
    return pymupdf.Rect(x0, o.y - size * 0.68, x1, o.y)


def _unnamed(name: str) -> bool:
    low = name.split("+", 1)[-1].lower()
    return not low or low.startswith("type3") or bool(re.fullmatch(r"f\d+|t3font_\d+", low))


def guess_look(page, span) -> tuple[bool, bool]:
    """(serif, bold) for text whose font says nothing about itself (unnamed Type 3 fonts, as Google Docs and
    some printers make). Bold is judged by darkness: each unnamed font on the page gets an average ink density
    (measured against each span's own size, so sizes compare fairly), and a font clearly darker than the
    lightest one is the bold one. With a single font
    on the page, compare against Helvetica and Helvetica Bold written at the same size."""
    size = span.get("size", 12)
    me = span.get("font", "")
    ink: dict[str, list[float]] = {}
    seen = 0
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            for sp in ln["spans"]:
                letters = sum(c.isalnum() for c in sp["text"])
                if letters < 3:
                    continue                    # punctuation-only fonts look light and would mislead
                f = sp.get("font", "")
                if f != me and not _unnamed(f):
                    continue                    # compare like with like
                if f != me and (seen > 60 or len(ink.get(f, [])) >= 6):
                    continue
                band = _span_band(sp)
                if band.width <= 1:
                    continue
                seen += 1
                ink.setdefault(f, []).append(_ink(page, band))
    mine = ink.get(me)
    if not mine:
        return False, False
    density = {f: sum(v) / len(v) for f, v in ink.items() if v}
    d = density[me]
    if len(density) > 1:
        return False, d > min(density.values()) * 1.18
    # one font only: closer to Helvetica or to Helvetica Bold?
    text = span["text"].strip()
    tmp = pymupdf.open()
    pg = tmp.new_page(width=pymupdf.get_text_length(text, "hebo", size) + 20, height=size * 3)
    pg.insert_text((5, size * 2), text, fontsize=size, fontname="helv")
    reg = _ink(pg, pymupdf.Rect(5, size * 2 - size * 0.68, 5 + pymupdf.get_text_length(text, "helv", size), size * 2))
    pg = tmp.new_page(width=pymupdf.get_text_length(text, "hebo", size) + 20, height=size * 3)
    pg.insert_text((5, size * 2), text, fontsize=size, fontname="hebo")
    bold = _ink(pg, pymupdf.Rect(5, size * 2 - size * 0.68, 5 + pymupdf.get_text_length(text, "hebo", size), size * 2))
    return False, abs(d - bold) < abs(d - reg)


def write_text(page, point, text: str, style: TextStyle, size: float | None = None, rotate: int = 0):
    """Write text in the style, embedding the font it needs."""
    name, file, buf = style.pdf_font(text)
    if buf is not None:
        page.insert_font(fontname=name, fontbuffer=buf)
        file = None
    return page.insert_text(point, text, fontsize=size or style.size, fontname=name, fontfile=file,
                            color=rgb(style.color), rotate=rotate)


class Floating:
    """A picture, signature or text box that can still be moved and resized before it goes into the page."""

    def __init__(self, kind: str, rect: pymupdf.Rect, data: bytes = b"", text: str = "", size: float = 12,
                 font: str = "helv", color=(0, 0, 0), lifted: bool = False, style: TextStyle | None = None,
                 signature: bool = False):
        self.kind = kind            # image | text
        self.rect = pymupdf.Rect(rect)
        self.data = data
        self.text = text
        if style is None:           # older callers: a standard font name, size and colour
            fam = next((f for f, (_, st) in FAMILIES.items() if font in st.values()), "Helvetica")
            key = next((k for k, v in FAMILIES[fam][1].items() if v == font), "")
            style = TextStyle(fam, size, "b" in key, "i" in key,
                              "#%02X%02X%02X" % tuple(int(c * 255) for c in color))
        self.style = style
        self.signature = signature  # a signature can go on several pages at once
        self.lifted = lifted        # taken off the page (the page no longer has it until it's placed)
        self.preview: QImage | None = None

    @property
    def size(self):
        return self.style.size

    @size.setter
    def size(self, v):
        self.style.size = v

    def make_preview(self, zoom: float):
        if self.kind == "image":
            if self.preview is None:
                self.preview = QImage.fromData(QByteArray(self.data))
            return
        # text: lay it out exactly as it will be written, on a transparent page
        tmp = pymupdf.open()
        pg = tmp.new_page(width=max(4, self.rect.width), height=max(4, self.rect.height))
        write_text(pg, pymupdf.Point(0, self.size * 0.82), self.text, self.style)
        z = max(1.0, zoom * 2)
        pix = pg.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=True)
        self.preview = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGBA8888).copy()


def text_box(text: str, size: float, font) -> tuple[float, float]:
    """Width and height of text; font is a TextStyle or a standard PDF font name."""
    lines = text.split("\n") or [""]
    f = font.font(text) if isinstance(font, TextStyle) else _measure_font(font, None, None)
    width = max(f.text_length(ln, fontsize=size) for ln in lines)
    return width + 2, size * (1.2 * (len(lines) - 1) + 1.05)


def rgb(hex_color: str):
    c = hex_color.lstrip("#")
    return tuple(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))


def hex_from_int(color: int) -> str:
    return f"#{(color >> 16) & 255:02X}{(color >> 8) & 255:02X}{color & 255:02X}"


# ------------------------------------------------------------------ canvas

class PageCanvas(QWidget):
    pressed = Signal(QPointF)
    dragged = Signal(QPointF)
    released = Signal(QPointF)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pix = QPixmap()
        self.drag_rect: QRectF | None = None
        self.ink: list[QPointF] = []
        self.selected: QRectF | None = None
        self.hover: QRectF | None = None
        self.ink_color = QColor("#1B1F27")
        self.floating: tuple[QImage | None, QRectF] | None = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)      # so Enter / Esc / Delete reach the editor while placing
        self.setCursor(Qt.CrossCursor)

    def set_pixmap(self, pm: QPixmap):
        self.pix = pm
        self.setFixedSize(pm.size() / pm.devicePixelRatio())
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.drawPixmap(0, 0, self.pix)
        blue = QColor(theme.ACCENT)
        if self.hover is not None:
            p.setPen(QPen(QColor(79, 70, 229, 130), 1, Qt.DashLine))
            p.setBrush(QColor(79, 70, 229, 16))
            p.drawRect(self.hover)
        if self.selected is not None:
            p.setPen(QPen(blue, 1.5))
            p.setBrush(QColor(79, 70, 229, 14))
            p.drawRect(self.selected)
            p.setBrush(QColor("white"))
            for pt in (self.selected.topLeft(), self.selected.topRight(), self.selected.bottomLeft(),
                       self.selected.bottomRight()):
                p.drawRect(QRectF(pt.x() - 3, pt.y() - 3, 6, 6))
        if self.drag_rect is not None:
            p.setPen(QPen(blue, 1.2, Qt.DashLine))
            p.setBrush(QColor(79, 70, 229, 28))
            p.drawRect(self.drag_rect.normalized())
        if self.floating is not None:
            img, fr = self.floating
            if img is not None and not img.isNull():
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.drawImage(fr, img)
            p.setPen(QPen(blue, 1.5, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(fr)
            p.setPen(QPen(blue, 1.5))
            p.setBrush(QColor("white"))
            for pt in (fr.topLeft(), fr.topRight(), fr.bottomLeft(), fr.bottomRight()):
                p.drawEllipse(QRectF(pt.x() - HANDLE / 2 - 1, pt.y() - HANDLE / 2 - 1, HANDLE + 2, HANDLE + 2))
        if len(self.ink) > 1:
            path = QPainterPath(self.ink[0])
            for pt in self.ink[1:]:
                path.lineTo(pt)
            p.setPen(QPen(self.ink_color, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.pressed.emit(e.position())

    def mouseMoveEvent(self, e):
        self.dragged.emit(e.position())

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.released.emit(e.position())


# ------------------------------------------------------------------ dialogs

class InlineEditor(QPlainTextEdit):
    """Edits text right on the page, over the words it replaces, in their font and size.
    Enter or a click elsewhere keeps the change (committed), Esc drops it (cancelled); Shift+Enter starts a
    new line in new text."""
    committed = Signal()
    cancelled = Signal()

    def __init__(self, canvas: QWidget, keep_focus_in: QWidget | None = None):
        super().__init__(canvas)
        self.setObjectName("InlineEditor")
        self.keep_focus_in = keep_focus_in      # clicking here (the format panel) doesn't end the edit
        self.done = False
        self.min_w = 20
        self.multiline = False
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.NoWrap)
        self.document().setDocumentMargin(1)
        self.setViewportMargins(0, 0, 0, 0)
        self.setContentsMargins(0, 0, 0, 0)
        self.setAccessibleName("Text on the page")
        self.textChanged.connect(self.fit)
        self.color = QColor("#000000")

    def set_style(self, font: QFont, color: str):
        self.setFont(font)
        self.document().setDefaultFont(font)
        self.color = QColor(color)
        # the app style sheet sets every widget's font: name this one's font there too, or it shows in Inter
        css_font = (f"font-family: '{font.family()}'; font-size: {font.pixelSize()}px;"
                    f" font-weight: {700 if font.bold() else 400}; font-style: {'italic' if font.italic() else 'normal'};")
        # white behind the letters hides the old text underneath; the accent outline shows what's being edited
        self.setStyleSheet(f"QPlainTextEdit#InlineEditor {{ {css_font} background: white; color: {color};"
                           f" border: 1.5px solid {theme.ACCENT}; border-radius: 2px; padding: 0; min-height: 0;"
                           f" selection-background-color: {theme.ACCENT_SOFT}; selection-color: {color}; }}")
        self.fit()

    def fit(self):
        fm = self.fontMetrics()
        lines = self.toPlainText().split("\n") or [""]
        w = max(fm.horizontalAdvance(ln) for ln in lines) + fm.horizontalAdvance("  ") + 6
        h = fm.lineSpacing() * len(lines) + 6
        self.resize(max(self.min_w, w), h)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            if self.multiline and e.modifiers() & Qt.ShiftModifier:
                self.insertPlainText("\n")
                return
            self.committed.emit()
            return
        if e.key() == Qt.Key_Escape:
            self.cancelled.emit()
            return
        super().keyPressEvent(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        if e.reason() == Qt.PopupFocusReason:     # a font list opened from the panel
            return
        QTimer.singleShot(0, self._maybe_commit)

    def _maybe_commit(self):
        if self.done:
            return
        w = QApplication.focusWidget()
        if w is self or (w is not None and self.keep_focus_in is not None
                         and (w is self.keep_focus_in or self.keep_focus_in.isAncestorOf(w))):
            return
        self.committed.emit()


class SignaturePad(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(440, 170)
        self.strokes: list[list[QPointF]] = []
        self.setCursor(Qt.CrossCursor)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("white"))
        p.setPen(QPen(QColor("#C9CDD4"), 1, Qt.DashLine))
        p.drawLine(30, 130, self.width() - 30, 130)
        p.setPen(QPen(QColor("#1B1F27"), 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for s in self.strokes:
            if len(s) > 1:
                path = QPainterPath(s[0])
                for pt in s[1:]:
                    path.lineTo(pt)
                p.drawPath(path)

    def mousePressEvent(self, e):
        self.strokes.append([e.position()])
        self.update()

    def mouseMoveEvent(self, e):
        if self.strokes and e.buttons() & Qt.LeftButton:
            self.strokes[-1].append(e.position())
            self.update()

    def clear(self):
        self.strokes = []
        self.update()

    def image(self) -> QImage | None:
        if not any(len(s) > 1 for s in self.strokes):
            return None
        img = QImage(self.size() * 3, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(3, 3)
        p.setPen(QPen(QColor("#0E1A3A"), 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for s in self.strokes:
            if len(s) > 1:
                path = QPainterPath(s[0])
                for pt in s[1:]:
                    path.lineTo(pt)
                p.drawPath(path)
        p.end()
        return img


class SignatureDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add your signature")
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 20, 20, 16)
        v.setSpacing(12)
        v.addWidget(label("Add your signature", "H2"))
        self.mode = Segmented([("draw", "Draw"), ("type", "Type")])
        v.addWidget(self.mode)
        self.stack = QStackedWidget()
        draw = QWidget()
        dv = QVBoxLayout(draw)
        dv.setContentsMargins(0, 0, 0, 0)
        self.pad = SignaturePad()
        dv.addWidget(self.pad)
        clear = button("Clear", icon="x")
        clear.clicked.connect(self.pad.clear)
        dv.addWidget(clear, 0, Qt.AlignLeft)
        self.stack.addWidget(draw)
        typed = QWidget()
        tv = QVBoxLayout(typed)
        tv.setContentsMargins(0, 0, 0, 0)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Type your name")
        self.name.setAccessibleName("Your name")
        self.preview = label()
        self.preview.setFixedSize(440, 110)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet(f"background: white; color: #0E1A3A; border: 1px solid {theme.BORDER}; border-radius: 6px;")
        f = QFont("Segoe Script")
        f.setPixelSize(40)
        self.preview.setFont(f)
        self.name.textChanged.connect(self.preview.setText)
        tv.addWidget(self.name)
        tv.addWidget(self.preview)
        self.stack.addWidget(typed)
        self.mode.changed.connect(lambda m: self.stack.setCurrentIndex(0 if m == "draw" else 1))
        v.addWidget(self.stack)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def png(self) -> bytes | None:
        if self.mode.value() == "draw":
            img = self.pad.image()
        else:
            text = self.name.text().strip()
            if not text:
                return None
            f = QFont("Segoe Script")
            f.setPixelSize(120)
            img = QImage(1400, 260, QImage.Format_ARGB32)
            img.fill(Qt.transparent)
            p = QPainter(img)
            p.setRenderHint(QPainter.Antialiasing)
            p.setFont(f)
            p.setPen(QColor("#0E1A3A"))
            p.drawText(img.rect(), Qt.AlignCenter, text)
            p.end()
        if img is None:
            return None
        # crop to the ink
        rect = None
        alpha = img.convertToFormat(QImage.Format_Alpha8)
        w, h = alpha.width(), alpha.height()
        bits = alpha.constBits()
        stride = alpha.bytesPerLine()
        data = bytes(bits)[: stride * h]
        xs, ys = [], []
        for y in range(0, h, 3):
            row = data[y * stride: y * stride + w]
            hits = [i for i in range(0, w, 3) if row[i]]
            if hits:
                ys.append(y)
                xs.extend((hits[0], hits[-1]))
        if xs:
            pad = 12
            rect = (max(0, min(xs) - pad), max(0, min(ys) - pad), min(w, max(xs) + pad), min(h, max(ys) + pad))
            img = img.copy(rect[0], rect[1], rect[2] - rect[0], rect[3] - rect[1])
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "PNG")
        return bytes(buf.data())


# ------------------------------------------------------------------ editor page

class EditorPage(QWidget):
    back = Signal()
    saved = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.doc: pymupdf.Document | None = None
        self.path: str | None = None
        self.cur = 0
        self.zoom = 1.0
        self.tool = "edit_text"
        self.undo_stack: list[bytes] = []
        self.redo_stack: list[bytes] = []
        self.dirty = False
        self.start: QPointF | None = None
        self.selected_annot = None
        self.float: Floating | None = None
        self.fmode = None           # None | "move" | corner index 0..3 while dragging a floating item
        self.fstart = None          # (press point, rect) when a move/resize began
        self.color = SWATCHES[0]
        self.inline: InlineEditor | None = None     # text being edited on the page
        self.inline_style: TextStyle | None = None
        self.inline_info = None                     # ("edit", span) or ("add", point)
        self._syncing = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._top_bar())
        self.body = QStackedWidget()
        root.addWidget(self.body, 1)

        empty = QWidget()
        ev = QVBoxLayout(empty)
        ev.setContentsMargins(60, 60, 60, 60)
        drop = DropZone("Drop a PDF to edit, or", "Changes are only saved when you click Save", height=280)
        drop.files_dropped.connect(lambda f: self.load(f[0]))
        drop.browse.connect(self._open)
        ev.addWidget(drop)
        ev.addStretch(1)
        self.body.addWidget(empty)

        work = QWidget()
        wl = QHBoxLayout(work)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(0)
        self.thumbs = QListWidget()
        self.thumbs.setObjectName("Thumbs")
        self.thumbs.setViewMode(QListView.IconMode)
        self.thumbs.setFlow(QListView.TopToBottom)
        self.thumbs.setWrapping(False)
        self.thumbs.setMovement(QListView.Static)
        self.thumbs.setIconSize(QSize(84, 118))
        self.thumbs.setFixedWidth(150)
        self.thumbs.setSpacing(6)
        self.thumbs.setStyleSheet(f"QListWidget#Thumbs {{ background: {theme.SIDEBAR}; border-right: 1px solid {theme.BORDER}; }}")
        self.thumbs.currentRowChanged.connect(self._goto)
        wl.addWidget(self.thumbs)

        center = QWidget()
        center.setObjectName("Canvas")
        cl = QVBoxLayout(center)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.scroll.setStyleSheet(f"QScrollArea {{ background: {theme.CANVAS}; }}")
        holder = QWidget()
        holder.setObjectName("Holder")
        holder.setAttribute(Qt.WA_StyledBackground, True)
        holder.setStyleSheet(f"#Holder {{ background: {theme.CANVAS}; }}")
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(24, 24, 24, 24)
        self.canvas = PageCanvas()
        hl.addWidget(self.canvas, 0, Qt.AlignHCenter | Qt.AlignTop)
        self.scroll.setWidget(holder)
        self.scroll.setWidgetResizable(True)
        self.scroll.viewport().installEventFilter(self)
        cl.addWidget(self.scroll, 1)
        cl.addWidget(self._zoom_bar())
        wl.addWidget(center, 1)
        wl.addWidget(self._side_panel())
        self.body.addWidget(work)

        self.canvas.pressed.connect(self._press)
        self.canvas.dragged.connect(self._drag)
        self.canvas.released.connect(self._release)

        for seq, fn in (("Return", self._enter), ("Enter", self._enter), ("Escape", self._escape),
                        ("Ctrl+S", self.save), ("Ctrl+Shift+S", self.save_as), ("Ctrl+Z", self.undo),
                        ("Ctrl+Y", self.redo), ("Ctrl+Shift+Z", self.redo), ("Delete", self._delete_selected),
                        ("Ctrl+=", lambda: self._zoom(1.2)), ("Ctrl++", lambda: self._zoom(1.2)),
                        ("Ctrl+-", lambda: self._zoom(1 / 1.2)), ("PgDown", lambda: self._goto(self.cur + 1)),
                        ("PgUp", lambda: self._goto(self.cur - 1))):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)
        self._set_tool("edit_text")
        self._update_buttons()

    # ---------------------------------------------------------------- layout pieces

    def _top_bar(self):
        bar = QWidget()
        bar.setObjectName("TopBar")
        bar.setAttribute(Qt.WA_StyledBackground, True)
        bar.setFixedHeight(56)
        bar.setStyleSheet(f"#TopBar {{ background: {theme.SIDEBAR}; border-bottom: 1px solid {theme.BORDER}; }}")
        h = QHBoxLayout(bar)
        h.setContentsMargins(12, 0, 16, 0)
        h.setSpacing(6)
        back = button("", "Ghost", "back", theme.SUB, tip="Back to all tools")
        back.clicked.connect(self.back.emit)
        h.addWidget(back)
        names = QVBoxLayout()
        names.setSpacing(0)
        self.file_label = ElidedLabel("Edit PDF")      # long names end in … (full name in the tooltip)
        self.file_label.setStyleSheet("font-weight: 600;")
        self.file_label.setFixedWidth(170)
        self.state_label = label("No file open", "Muted")
        names.addWidget(self.file_label)
        names.addWidget(self.state_label)
        h.addLayout(names)
        # like closing a tab: right beside the file's name
        self.close_btn = button("", "Ghost", "x", theme.SUB, tip="Close file (asks to save changes first)")
        self.close_btn.setAccessibleName("Close file")
        self.close_btn.clicked.connect(lambda: self.close_file())
        h.addWidget(self.close_btn)
        h.addStretch(1)
        tools = QWidget()
        tools.setStyleSheet(f"QWidget#ToolGroup {{ background: {theme.BG}; border: 1px solid {theme.BORDER}; border-radius: 10px; }}")
        tools.setObjectName("ToolGroup")
        tools.setAttribute(Qt.WA_StyledBackground, True)
        th = QHBoxLayout(tools)
        th.setContentsMargins(3, 3, 3, 3)
        th.setSpacing(2)
        self.tool_group = QButtonGroup(self)
        self.tool_buttons = {}
        for key, text, ic, _ in TOOLS:
            b = QPushButton()
            b.setObjectName("Tool")
            b.setCheckable(True)
            b.setIcon(icons.icon(ic, theme.SUB, 16, active=theme.ACCENT))
            b.setIconSize(QSize(16, 16))
            b.setToolTip(text)
            b.setAccessibleName(text)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self._set_tool(k))
            self.tool_group.addButton(b)
            th.addWidget(b)
            self.tool_buttons[key] = b
        h.addWidget(tools)
        h.addStretch(1)
        self.undo_btn = button("", "Ghost", "undo", theme.SUB, tip="Undo (Ctrl+Z)")
        self.redo_btn = button("", "Ghost", "redo", theme.SUB, tip="Redo (Ctrl+Y)")
        self.undo_btn.clicked.connect(self.undo)
        self.redo_btn.clicked.connect(self.redo)
        h.addWidget(self.undo_btn)
        h.addWidget(self.redo_btn)
        open_btn = button("", "Ghost", "folder", theme.SUB, tip="Open another PDF")
        open_btn.setAccessibleName("Open another PDF")
        open_btn.clicked.connect(self._open)
        self.save_as_btn = button("Save as…")
        self.save_as_btn.clicked.connect(self.save_as)
        self.save_btn = button("Save", "PrimarySmall")
        self.save_btn.clicked.connect(self.save)
        for b in (open_btn, self.save_as_btn, self.save_btn):
            h.addWidget(b)
        for b in (back, self.close_btn, self.undo_btn, self.redo_btn, open_btn):    # icon-only: keep them compact
            b.setFixedWidth(38)
        return bar

    def _zoom_bar(self):
        bar = QWidget()
        bar.setObjectName("ZoomBar")
        bar.setAttribute(Qt.WA_StyledBackground, True)
        bar.setFixedHeight(48)
        bar.setStyleSheet(f"#ZoomBar {{ background: {theme.CANVAS}; }}")
        h = QHBoxLayout(bar)
        h.setContentsMargins(0, 0, 0, 8)
        h.addStretch(1)
        pill = QWidget()
        pill.setObjectName("Pill")
        pill.setStyleSheet(f"#Pill {{ background: {theme.SURFACE}; border: 1px solid {theme.BORDER}; border-radius: 10px; }}")
        ph = QHBoxLayout(pill)
        ph.setContentsMargins(4, 2, 10, 2)
        ph.setSpacing(4)
        out = button("", "Ghost", "minus", theme.SUB, tip="Zoom out")
        inn = button("", "Ghost", "plus", theme.SUB, tip="Zoom in")
        fit = button("Fit", "Ghost", tip="Fit to width")
        out.clicked.connect(lambda: self._zoom(1 / 1.2))
        inn.clicked.connect(lambda: self._zoom(1.2))
        fit.clicked.connect(self._fit)
        self.zoom_label = label("100%")
        self.zoom_label.setFixedWidth(44)
        self.zoom_label.setAlignment(Qt.AlignCenter)
        self.page_label = label("", "Sub")
        for w in (out, self.zoom_label, inn, fit, self.page_label):
            ph.addWidget(w)
        h.addWidget(pill)
        h.addStretch(1)
        return bar

    def _side_panel(self):
        outer = QScrollArea()
        outer.setObjectName("PanelScroll")
        outer.setFixedWidth(260)
        outer.setWidgetResizable(True)
        outer.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.setFrameShape(QFrame.NoFrame)
        panel = QWidget()
        panel.setObjectName("Panel")
        outer.setWidget(panel)
        v = QVBoxLayout(panel)
        v.setContentsMargins(20, 22, 20, 20)
        v.setSpacing(12)

        # text format: applies to the text being edited, the new text box being placed, and new text
        self.text_section = QWidget()
        tv = QVBoxLayout(self.text_section)
        tv.setContentsMargins(0, 0, 0, 0)
        tv.setSpacing(10)
        tv.addWidget(label("TEXT", "Section"))
        self.font_box = QComboBox()
        self.font_box.setAccessibleName("Font")
        for fam in FAMILIES:
            self.font_box.addItem(fam, fam)
        tv.addWidget(self.font_box)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.size_box = QDoubleSpinBox()
        self.size_box.setRange(4, 144)
        self.size_box.setDecimals(1)
        self.size_box.setSingleStep(1)
        self.size_box.setValue(12)
        self.size_box.setSuffix(" pt")
        self.size_box.setAccessibleName("Font size")
        self.size_box.setFixedWidth(88)
        row.addWidget(self.size_box)
        toggle_qss = (f"QPushButton {{ min-width: 36px; max-width: 36px; padding: 0; }}"
                      f"QPushButton:checked {{ background: {theme.ACCENT_SOFT}; color: {theme.ACCENT_TEXT};"
                      f" border-color: {theme.ACCENT}; }}")
        self.bold = button("B", tip="Bold")
        self.bold.setAccessibleName("Bold")
        self.italic = button("I", tip="Italic")
        self.italic.setAccessibleName("Italic")
        for b, css in ((self.bold, "font-weight: 800;"), (self.italic, "font-style: italic; font-family: Times New Roman; font-size: 15px;")):
            b.setCheckable(True)
            b.setStyleSheet(toggle_qss.replace("padding: 0;", "padding: 0; " + css, 1))
            row.addWidget(b)
        row.addStretch(1)
        tv.addLayout(row)
        tv.addWidget(label("Colour", "FieldLabel"))
        sw = QHBoxLayout()
        sw.setSpacing(8)
        self.swatch_group = QButtonGroup(self)
        self.swatches = {}
        for c in SWATCHES:
            b = QPushButton()
            b.setCheckable(True)
            b.setFixedSize(24, 24)
            b.setAccessibleName(f"Colour {c}")
            b.setToolTip(c)
            b.setStyleSheet(f"QPushButton {{ background: {c}; border: 1px solid rgba(16,24,40,0.18); border-radius: 12px; min-height: 0; padding: 0; }}"
                            f"QPushButton:checked {{ border: 2px solid {theme.ACCENT}; }}")
            b.setChecked(c == self.color)
            b.clicked.connect(lambda _=False, c=c: self._set_color(c))
            self.swatch_group.addButton(b)
            self.swatches[c] = b
            sw.addWidget(b)
        sw.addStretch(1)
        tv.addLayout(sw)
        self.font_box.currentIndexChanged.connect(lambda _i: self._format_changed("family"))
        self.size_box.valueChanged.connect(lambda _v: self._format_changed("size"))
        self.bold.toggled.connect(lambda _c: self._format_changed("bold"))
        self.italic.toggled.connect(lambda _c: self._format_changed("italic"))
        v.addWidget(self.text_section)

        v.addWidget(label("Line width (draw, shape)", "FieldLabel"))
        self.width_box = QSpinBox()
        self.width_box.setRange(1, 12)
        self.width_box.setValue(2)
        self.width_box.setAccessibleName("Line width")
        v.addWidget(self.width_box)

        # signature: the same signature, same place and size, on several pages
        self.sign_section = QWidget()
        sv = QVBoxLayout(self.sign_section)
        sv.setContentsMargins(0, 6, 0, 0)
        sv.setSpacing(8)
        sv.addWidget(hline())
        sv.addSpacing(4)
        sv.addWidget(label("SIGN ON", "Section"))
        self.sign_scope = Segmented([("page", "This page"), ("all", "All"), ("pages", "Pages")], "page")
        self.sign_scope.setAccessibleName("Pages to sign")
        sv.addWidget(self.sign_scope)
        self.sign_pages = QLineEdit()
        self.sign_pages.setPlaceholderText("e.g. 1-3, 5")
        self.sign_pages.setAccessibleName("Pages to sign, for example 1-3, 5")
        sv.addWidget(self.sign_pages)
        self.sign_note = label("", "Note", wrap=True)
        sv.addWidget(self.sign_note)
        self.sign_scope.changed.connect(lambda _v: self._sign_scope_changed())
        self.sign_pages.textChanged.connect(lambda _t: self._sign_scope_changed())
        v.addWidget(self.sign_section)

        v.addSpacing(6)
        v.addWidget(hline())
        v.addSpacing(6)
        v.addWidget(label("PAGE", "Section"))
        for text, ic, fn, danger in (("Rotate page", "rotate", self._rotate, False),
                                     ("Insert blank page", "file-plus", self._insert_blank, False),
                                     ("Extract page", "download", self._extract, False),
                                     ("Delete page", "trash", self._delete_page, True)):
            b = button(text, "Danger" if danger else "Ghost", ic, theme.ACCENT_TEXT if danger else theme.TEXT_SOFT)
            b.setStyleSheet("text-align: left; padding: 0 6px;")
            b.clicked.connect(fn)
            v.addWidget(b)
        v.addStretch(1)
        self.tool_name = label("", "H2")
        v.addWidget(self.tool_name)
        self.hint = label("", "Note", wrap=True)
        v.addWidget(self.hint)
        self._sign_scope_changed()
        return outer

    # ---------------------------------------------------------------- text format

    def _panel_style(self) -> TextStyle:
        """The format chosen on the right, for new text."""
        fam = self.font_box.currentData() or "Helvetica"
        return TextStyle(fam if fam in FAMILIES else "Helvetica", self.size_box.value(), self.bold.isChecked(),
                         self.italic.isChecked(), self.color)

    def _show_style(self, st: TextStyle):
        """Put a style's values in the panel (without treating it as a change)."""
        self._syncing = True
        try:
            i = self.font_box.findData(ORIGINAL)
            if st.family == ORIGINAL:
                label_ = f"{st.orig_name or 'Original'} (original)"
                if i < 0:
                    self.font_box.insertItem(0, label_, ORIGINAL)
                else:
                    self.font_box.setItemText(i, label_)
            elif i >= 0:
                self.font_box.removeItem(i)
            self.font_box.setCurrentIndex(max(0, self.font_box.findData(st.family)))
            self.size_box.setValue(round(st.size, 1))
            self.bold.setChecked(st.bold)
            self.italic.setChecked(st.italic)
            self.color = st.color
            self.canvas.ink_color = QColor(st.color)
            for c, b in self.swatches.items():
                b.setChecked(c.upper() == st.color.upper())
            if st.color.upper() not in (c.upper() for c in self.swatches):
                self.swatch_group.setExclusive(False)
                for b in self.swatches.values():
                    b.setChecked(False)
                self.swatch_group.setExclusive(True)
            can_b, can_i = st.supports()
            self.bold.setEnabled(can_b or st.bold)
            self.italic.setEnabled(can_i or st.italic)
        finally:
            self._syncing = False

    def _drop_original_choice(self):
        i = self.font_box.findData(ORIGINAL)
        if i >= 0:
            self._syncing = True
            self.font_box.removeItem(i)
            self._syncing = False

    def _format_changed(self, what: str):
        """A format control changed: apply it to the text being edited or placed."""
        if getattr(self, "_syncing", False):
            return
        target = None
        if self.inline is not None:
            target = self.inline_style
        elif self.float is not None and self.float.kind == "text":
            target = self.float.style
        if target is None:
            st = self._panel_style()
            can_b, can_i = st.supports()
            self.bold.setEnabled(can_b)
            self.italic.setEnabled(can_i)
            return
        if what == "family":
            target.family = self.font_box.currentData() or "Helvetica"
        elif what == "size":
            target.size = self.size_box.value()
        elif what == "bold":
            target.bold = self.bold.isChecked()
        elif what == "italic":
            target.italic = self.italic.isChecked()
        elif what == "color":
            target.color = self.color
        can_b, can_i = target.supports()
        self.bold.setEnabled(can_b or target.bold)
        self.italic.setEnabled(can_i or target.italic)
        if self.inline is not None:
            self.inline.set_style(target.qfont(self.zoom), target.color)
            self._place_inline()
            if what != "size":                  # typing a size keeps the focus in the size box
                self.inline.setFocus()
        else:
            f = self.float
            w, h = text_box(f.text, f.size, f.style)
            f.rect = pymupdf.Rect(f.rect.x0, f.rect.y0, f.rect.x0 + w, f.rect.y0 + h)
            f.make_preview(self.zoom)
            self._show_float()
            self.canvas.setFocus()

    # ---------------------------------------------------------------- signature pages

    def _sign_scope_changed(self):
        scope = self.sign_scope.value()
        self.sign_pages.setVisible(scope == "pages")
        targets, err = self._sign_targets()
        self.sign_note.setObjectName("Error" if err else "Note")
        if err:
            self.sign_note.setText(err)
        elif scope == "page" or self.doc is None:
            self.sign_note.setText("Only the page you’re on." if scope == "page" else
                                   "The signature goes in the same place and size on each page.")
        else:
            n = len(targets)
            self.sign_note.setText(f"{n} page{'s' if n != 1 else ''} · same place and size on each.")
        self.sign_note.style().unpolish(self.sign_note)
        self.sign_note.style().polish(self.sign_note)

    def _sign_targets(self) -> tuple[list[int], str]:
        """0-based pages the signature goes on, and an error message if the page list can't be read."""
        if self.doc is None:
            return [], ""
        scope = self.sign_scope.value()
        if scope == "all":
            return list(range(self.doc.page_count)), ""
        if scope == "pages":
            text = self.sign_pages.text().strip()
            if not text:
                return [], "Type the pages, for example 1-3, 5."
            try:
                pages = sorted({p for g in parse_pages(text, self.doc.page_count) for p in g})
            except PdfError as e:
                return [], str(e)
            return (pages, "") if pages else ([], "None of those pages are in this file.")
        return [self.cur], ""

    # ---------------------------------------------------------------- open / save

    def _open(self):
        if not self._confirm_discard():
            return
        files = pick_files(self, {".pdf"}, multi=False)
        if files:
            self.load(files[0], ask=False)

    def load(self, path: str, ask: bool = True):
        if ask and not self._confirm_discard():
            return
        try:
            doc = run_blocking(lambda progress: open_pdf(path), f"Opening {Path(path).name}")
        except JobFailed as e:
            if str(e):
                QMessageBox.warning(self, "Edit PDF", str(e))
            return
        self._end_inline(commit=False)
        self.float = None
        self.doc, self.path, self.cur = doc, path, 0
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.dirty = False
        self.body.setCurrentIndex(1)
        self._rebuild_thumbs()
        self._fit()
        self._update_buttons()
        self._sign_scope_changed()

    def close_file(self, ask: bool = True) -> bool:
        """Close the PDF and go back to the empty drop screen. Asks about unsaved changes unless ask=False.
        Returns False if the user chose to keep it open."""
        if ask and self.doc is not None and not self._confirm_discard():
            return False
        self._end_inline(commit=False)
        self.float = None
        self.fmode = self.fstart = None
        self.start = None
        self.selected_annot = None
        self.doc, self.path, self.cur = None, None, 0
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.dirty = False
        self.thumbs.clear()
        self.canvas.floating = None
        self.canvas.selected = self.canvas.hover = self.canvas.drag_rect = None
        self.canvas.ink = []
        self.canvas.set_pixmap(QPixmap(1, 1))
        self.page_label.setText("")
        self.body.setCurrentIndex(0)
        self._set_tool(self.tool)
        self._update_buttons()
        return True

    def has_unsaved(self) -> bool:
        if self.float is not None or self.inline is not None:
            return True
        return bool(self.doc and self.dirty)

    def _confirm_discard(self) -> bool:
        if not self.has_unsaved():
            return True
        r = QMessageBox.question(self, "Unsaved changes", f"Save changes to {Path(self.path).name}?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save()
        return r == QMessageBox.Discard

    def confirm_close(self) -> bool:
        return self._confirm_discard()

    def save(self) -> bool:
        if not self.doc:
            return False
        self._end_inline(commit=True)
        self._place()
        return self._write(self.path)

    def save_as(self) -> bool:
        if not self.doc:
            return False
        self._end_inline(commit=True)
        self._place()
        target, _ = QFileDialog.getSaveFileName(self, "Save as", str(Path(self.path).with_name(Path(self.path).stem + "_edited.pdf")),
                                                "PDF (*.pdf)")
        if not target:
            return False
        if self._write(target):
            self.path = target
            self._update_buttons()
            return True
        return False

    def _write(self, target: str) -> bool:
        doc = self.doc
        try:
            # on a worker thread behind the busy overlay: big files take a while to compress
            run_blocking(lambda progress: doc.save(target, garbage=3, deflate=True), f"Saving {Path(target).name}")
        except JobFailed as e:
            QMessageBox.warning(self, "Save", f"Couldn’t save the file. Is it open in another program?\n\n{e}")
            return False
        self.dirty = False
        self._update_buttons()
        self.saved.emit(target)
        return True

    # ---------------------------------------------------------------- undo

    def _snapshot(self):
        self.undo_stack.append(self.doc.tobytes())
        if len(self.undo_stack) > 20:
            self.undo_stack.pop(0)
        self.redo_stack.clear()
        self.dirty = True

    def _restore(self, data: bytes):
        self.doc = pymupdf.open("pdf", data)
        self.cur = min(self.cur, self.doc.page_count - 1)
        self.selected_annot = None
        self.canvas.selected = None
        self.dirty = True
        self._rebuild_thumbs()
        self._render()

    def undo(self):
        if self.inline is not None:
            self._end_inline(commit=False)
            return
        if self.float is not None:
            self._cancel_float()
            return
        if self.doc and self.undo_stack:
            self.redo_stack.append(self.doc.tobytes())
            self._restore(self.undo_stack.pop())

    def redo(self):
        self._end_inline(commit=True)
        self._place()
        if self.doc and self.redo_stack:
            self.undo_stack.append(self.doc.tobytes())
            self._restore(self.redo_stack.pop())

    # ---------------------------------------------------------------- display

    def _page(self):
        return self.doc[self.cur]

    def _render(self):
        if not self.doc:
            return
        ratio = self.devicePixelRatioF()
        pix = self._page().get_pixmap(matrix=pymupdf.Matrix(self.zoom * ratio, self.zoom * ratio), alpha=False)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(ratio)
        self.canvas.set_pixmap(pm)
        self._show_float()
        self.zoom_label.setText(f"{self.zoom * 100:.0f}%")
        self.page_label.setText(f"  Page {self.cur + 1} of {self.doc.page_count}")
        self._update_buttons()

    def _thumb(self, pno: int) -> QPixmap:
        page = self.doc[pno]
        z = 84 * 2 / page.rect.width
        pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False)
        pm = QPixmap.fromImage(QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy())
        pm.setDevicePixelRatio(2)
        return pm

    def _thumb_image(self, pno: int) -> QImage:
        page = self.doc[pno]
        z = 84 * 2 / page.rect.width
        pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False)
        return QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()

    def _rebuild_thumbs(self):
        n = self.doc.page_count
        if n > 12:
            # long files: draw the page list on a worker thread, behind the busy overlay with progress
            def work(progress):
                out = []
                for i in range(n):
                    progress(i * 100 // n, f"Page {i + 1} of {n}")
                    out.append(self._thumb_image(i))
                return out
            try:
                images = run_blocking(work, "Preparing pages")
            except JobFailed:
                images = [self._thumb_image(i) for i in range(n)]
        else:
            images = [self._thumb_image(i) for i in range(n)]
        self.thumbs.blockSignals(True)
        self.thumbs.clear()
        for i, img in enumerate(images):
            pm = QPixmap.fromImage(img)
            pm.setDevicePixelRatio(2)
            it = QListWidgetItem(pm, str(i + 1))
            it.setTextAlignment(Qt.AlignHCenter)
            self.thumbs.addItem(it)
        self.thumbs.setCurrentRow(self.cur)
        self.thumbs.blockSignals(False)

    def _refresh_thumb(self):
        it = self.thumbs.item(self.cur)
        if it:
            it.setIcon(self._thumb(self.cur))

    def _goto(self, pno: int):
        if not self.doc or not (0 <= pno < self.doc.page_count):
            return
        if pno != self.cur:
            self._end_inline(commit=True)
            self._place()
        self.cur = pno
        self.canvas.selected = None
        self.selected_annot = None
        self.thumbs.blockSignals(True)
        self.thumbs.setCurrentRow(pno)
        self.thumbs.blockSignals(False)
        self._render()
        self.scroll.verticalScrollBar().setValue(0)

    def _zoom(self, factor: float):
        if self.doc:
            self._end_inline(commit=True)
            self.zoom = max(0.25, min(4.0, self.zoom * factor))
            self._render()

    def _fit(self):
        if self.doc:
            avail = max(300, self.scroll.viewport().width() - 60)
            self.zoom = max(0.3, min(2.0, avail / self._page().rect.width))
            self._render()

    def eventFilter(self, obj, e):
        if e.type() == e.Type.Wheel and e.modifiers() & Qt.ControlModifier:
            self._zoom(1.1 if e.angleDelta().y() > 0 else 1 / 1.1)
            return True
        return super().eventFilter(obj, e)

    def _update_buttons(self):
        has = self.doc is not None
        self.undo_btn.setEnabled(has and bool(self.undo_stack))
        self.redo_btn.setEnabled(has and bool(self.redo_stack))
        self.save_btn.setEnabled(has)
        self.save_as_btn.setEnabled(has)
        self.close_btn.setEnabled(has)
        if has:
            self.file_label.setText(Path(self.path).name)
            self.state_label.setText("Unsaved changes" if self.dirty else "All changes saved")
        else:
            self.file_label.setText("Edit PDF")
            self.state_label.setText("No file open")

    # ---------------------------------------------------------------- tools

    def set_tool(self, key: str):
        self._set_tool(key)

    def _set_tool(self, key: str):
        if self.doc is not None:
            self._end_inline(commit=True)
            self._place()
        self.tool = key
        self.sign_section.setVisible(key == "sign")
        self.tool_buttons[key].setChecked(True)
        self.tool_name.setText(next(t[1] for t in TOOLS if t[0] == key))
        self.hint.setText(next(t[3] for t in TOOLS if t[0] == key))
        self.canvas.setCursor(Qt.ArrowCursor if key == "select" else
                              Qt.IBeamCursor if key in ("edit_text", "add_text") else Qt.CrossCursor)
        self.canvas.hover = None
        self.canvas.update()

    def _set_color(self, c):
        self.color = c
        self.canvas.ink_color = QColor(c)
        self._format_changed("color")

    def _to_pdf(self, pt: QPointF) -> pymupdf.Point:
        return pymupdf.Point(pt.x() / self.zoom, pt.y() / self.zoom) * self._page().derotation_matrix

    def _to_view(self, r: pymupdf.Rect) -> QRectF:
        v = r * self._page().rotation_matrix
        return QRectF(v.x0 * self.zoom, v.y0 * self.zoom, v.width * self.zoom, v.height * self.zoom)

    def _span_at(self, p: pymupdf.Point):
        for b in self._page().get_text("dict")["blocks"]:
            if b.get("type") != 0:
                continue
            for line in b["lines"]:
                for span in line["spans"]:
                    if pymupdf.Rect(span["bbox"]).contains(p) and span["text"].strip():
                        return span
        return None

    def _annot_at(self, p: pymupdf.Point):
        for a in self._page().annots() or []:
            if a.rect.contains(p):
                return a
        return None

    def _press(self, pos: QPointF):
        if not self.doc:
            return
        if self.inline is not None:
            adding = self.inline_info[0] == "add"
            self._end_inline(commit=True)          # a click outside the text being edited keeps it
            if adding or self.tool != "edit_text":
                return                             # (editing other text can start with the same click)
        if self.float is not None:
            hit = self._float_hit(pos)
            if hit is not None:
                self.fmode = hit
                self.fstart = (pos, QRectF(self.canvas.floating[1]))
                return
            self._place()
            if self.tool in ("image", "sign", "add_text", "select"):
                return                  # a click outside just finishes placing
        p = self._to_pdf(pos)
        t = self.tool
        if t in ("draw", "highlight", "shape", "whiteout"):
            self.start = pos
            self.canvas.ink = [pos] if t == "draw" else []
            return
        if t == "select":
            a = self._annot_at(p)
            self.selected_annot = a.xref if a else None
            self.canvas.selected = self._to_view(a.rect) if a else None
            if a is None and self._lift_image(p):
                self.fmode = "move"
                self.fstart = (pos, QRectF(self.canvas.floating[1]))
            self.canvas.update()
        elif t == "edit_text":
            self._edit_text(p)
        elif t == "add_text":
            self._add_text(p)
        elif t == "image":
            self._add_image(p)
        elif t == "sign":
            self._add_signature(p)

    def _drag(self, pos: QPointF):
        if not self.doc:
            return
        if self.float is not None:
            if self.fmode is not None:
                self._float_drag(pos)
                return
            hit = self._float_hit(pos)
            self.canvas.setCursor(Qt.SizeAllCursor if hit == "move" else
                                  Qt.SizeFDiagCursor if hit in (0, 3) else Qt.SizeBDiagCursor if hit in (1, 2) else
                                  self._tool_cursor())
            if hit is None and self.start is None:
                return
        elif self.tool == "select":
            # show which pictures can be picked up
            over = self._image_at(self._to_pdf(pos)) is not None and self._annot_at(self._to_pdf(pos)) is None
            self.canvas.setCursor(Qt.OpenHandCursor if over else Qt.ArrowCursor)
        if self.start is None:
            if self.tool == "edit_text":
                span = self._span_at(self._to_pdf(pos))
                self.canvas.hover = self._to_view(pymupdf.Rect(span["bbox"])) if span else None
                self.canvas.update()
            return
        if self.tool == "draw":
            self.canvas.ink.append(pos)
        else:
            self.canvas.drag_rect = QRectF(self.start, pos)
        self.canvas.update()

    def _release(self, pos: QPointF):
        if self.fmode is not None:
            self.fmode = None
            self.fstart = None
            if self.float is not None:
                self.float.rect = self._view_to_pdf_rect(self.canvas.floating[1])
                if self.float.kind == "text":
                    self.float.make_preview(self.zoom)
                self._show_float()
            return
        if not self.doc or self.start is None:
            return
        t = self.tool
        a, b = self._to_pdf(self.start), self._to_pdf(pos)
        rect = pymupdf.Rect(a, b).normalize()
        ink = [self._to_pdf(q) for q in self.canvas.ink]
        self.start = None
        self.canvas.drag_rect = None
        self.canvas.ink = []
        self.canvas.update()
        page = self._page()
        color = rgb(self.color)
        width = self.width_box.value()
        if t == "draw" and len(ink) > 1:
            self._snapshot()
            annot = page.add_ink_annot([[(q.x, q.y) for q in ink]])
            annot.set_colors(stroke=color)
            annot.set_border(width=width)
            annot.update()
        elif t == "shape" and rect.width > 3 and rect.height > 3:
            self._snapshot()
            annot = page.add_rect_annot(rect)
            annot.set_colors(stroke=color)
            annot.set_border(width=width)
            annot.update()
        elif t == "highlight" and rect.width > 2:
            words = [pymupdf.Rect(w[:4]) for w in page.get_text("words") if pymupdf.Rect(w[:4]).intersects(rect)]
            self._snapshot()
            annot = page.add_highlight_annot(words or [rect])
            annot.update()
        elif t == "whiteout" and rect.width > 2 and rect.height > 2:
            self._snapshot()
            page.add_redact_annot(rect, fill=(1, 1, 1))
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS)
        else:
            return
        self._changed()

    def _changed(self):
        self.dirty = True
        self._render()
        self._refresh_thumb()

    def _edit_text(self, p):
        span = self._span_at(p)
        if not span:
            self.hint.setText("No text there. Click directly on a word, or use Add text.")
            return
        st = TextStyle.of_span(self._page(), span)
        self._begin_inline(("edit", span), st, span["text"], pymupdf.Rect(span["bbox"]))

    def _add_text(self, p):
        st = self._panel_style()
        h = st.size * 1.2
        self._begin_inline(("add", p), st, "", pymupdf.Rect(p.x, p.y - h * 0.6, p.x + 40, p.y + h * 0.4))

    # ---------------------------------------------------------------- editing text on the page

    def _begin_inline(self, info, style: TextStyle, text: str, rect: pymupdf.Rect):
        self._end_inline(commit=True)
        self.panel_before = self._panel_style()
        self.inline_info, self.inline_style = info, style
        self.inline_rect = rect
        self.inline_initial = (text, self._style_key(style))
        ed = InlineEditor(self.canvas, keep_focus_in=self.text_section)
        ed.multiline = info[0] == "add"
        ed.setPlainText(text)
        ed.min_w = max(20, int(self._to_view(rect).width()) + 8)
        ed.set_style(style.qfont(self.zoom), style.color)
        ed.committed.connect(lambda: self._end_inline(commit=True))
        ed.cancelled.connect(lambda: self._end_inline(commit=False))
        self.inline = ed
        self._place_inline()
        ed.show()
        ed.setFocus()
        ed.selectAll()
        self.canvas.hover = None
        self.canvas.update()
        self._show_style(style)
        self.hint.setText(EDITING_HINT)

    def _place_inline(self):
        """Line the editor's text up with the words it replaces."""
        ed = self.inline
        if ed is None:
            return
        v = self._to_view(self.inline_rect)
        fm = ed.fontMetrics()
        if self.inline_info[0] == "edit":
            # put the editor's baseline on the span's baseline
            origin = self._to_view(pymupdf.Rect(self.inline_info[1]["origin"], self.inline_info[1]["origin"]))
            top = origin.top() - fm.ascent() - 1 - 1.5
        else:
            top = v.top()
        ed.fit()
        ed.move(int(v.left() - 2.5), int(top))
        ed.raise_()

    def _end_inline(self, commit: bool = True):
        """Finish editing text on the page: write it (commit) or drop it."""
        ed = self.inline
        if ed is None or ed.done:
            return
        ed.done = True
        text = ed.toPlainText()
        info, st = self.inline_info, self.inline_style
        self.inline = None
        self.inline_info = self.inline_style = None
        ed.hide()
        ed.deleteLater()
        self._drop_original_choice()
        self._show_style(getattr(self, "panel_before", None) or self._panel_style())
        self._set_hint()
        self.canvas.setFocus()
        if not commit or self.doc is None:
            return
        if info[0] == "add":
            if not text.strip():
                return
            p = info[1]
            w, h = text_box(text, st.size, st)
            st.family = st.base_family()
            self._start_float(Floating("text", pymupdf.Rect(p.x, p.y - st.size * 0.8, p.x + w, p.y - st.size * 0.8 + h),
                                       text=text, style=st))
            return
        span = info[1]
        if (text, self._style_key(st)) == self.inline_initial:
            return                                  # nothing changed: leave the page as it was
        page = self._page()
        # the rest of the line moves along when the text gets longer or shorter (so nothing overlaps)
        after = self._rest_of_line(span) if text.strip() else []
        delta = 0.0
        if after:
            new_w = st.font(text).text_length(text, fontsize=st.size)
            old_w = st.font(span["text"]).text_length(span["text"], fontsize=span["size"]) \
                if st.uses_original() else pymupdf.Rect(span["bbox"]).width
            delta = new_w - old_w
            if abs(delta) < 0.5:
                after = []
        moved = [(sp, TextStyle.of_span(page, sp)) for sp in after]     # read their look before removing them
        # will the longer text run into other text further along (another column, say)?
        o = pymupdf.Point(span["origin"])
        end = (max(pymupdf.Rect(sp["bbox"]).x1 for sp in after) + delta) if after else \
            o.x + st.font(text).text_length(text, fontsize=st.size)
        mine = [pymupdf.Rect(span["bbox"])] + [pymupdf.Rect(sp["bbox"]) for sp in after]
        band_top, band_bottom = o.y - st.size * 0.7, o.y
        clash = text.strip() and any(
            w[0] < end and w[2] > pymupdf.Rect(span["bbox"]).x1 and w[1] < band_bottom and w[3] > band_top
            and not any(pymupdf.Rect(w[:4]).intersects(m) for m in mine)
            for w in page.get_text("words"))
        self._snapshot()
        try:
            for r in [pymupdf.Rect(span["bbox"])] + [pymupdf.Rect(sp["bbox"]) for sp, _ in moved]:
                page.add_redact_annot(r, fill=False)
        except TypeError:
            for r in [pymupdf.Rect(span["bbox"])] + [pymupdf.Rect(sp["bbox"]) for sp, _ in moved]:
                page.add_redact_annot(r)
        kw = {"images": pymupdf.PDF_REDACT_IMAGE_NONE}
        if hasattr(pymupdf, "PDF_REDACT_LINE_ART_NONE"):
            kw["graphics"] = pymupdf.PDF_REDACT_LINE_ART_NONE
        page.apply_redactions(**kw)
        if text.strip():
            write_text(page, span["origin"], text, st, rotate=page.rotation)
        for sp, sst in moved:
            so = pymupdf.Point(sp["origin"])
            write_text(page, pymupdf.Point(so.x + delta, so.y), sp["text"], sst)
        self._changed()
        if clash:
            self.hint.setText("The new text is longer than the room on this line and now overlaps the text after "
                              "it. Shorten it, make it smaller, or press Ctrl+Z to undo.")

    def _rest_of_line(self, span) -> list:
        """The spans after this one on the same line (upright pages and left-to-right lines only)."""
        page = self._page()
        if page.rotation:
            return []
        box = pymupdf.Rect(span["bbox"])
        for b in page.get_text("dict")["blocks"]:
            for ln in b.get("lines", []):
                if tuple(round(v, 3) for v in ln.get("dir", (1, 0))) != (1.0, 0.0):
                    continue
                spans = ln["spans"]
                for i, sp in enumerate(spans):
                    if sp["text"] == span["text"] and pymupdf.Rect(sp["bbox"]) == box:
                        return [x for x in spans[i + 1:] if x["text"].strip() and x["bbox"][0] >= box.x1 - 1]
        return []

    @staticmethod
    def _style_key(st: TextStyle):
        return st.family, round(st.size, 2), st.bold, st.italic, st.color.upper()

    def _enter(self):
        if self.inline is not None:
            self._end_inline(commit=True)
        else:
            self._place()

    def _escape(self):
        if self.inline is not None:
            self._end_inline(commit=False)
        else:
            self._cancel_float()

    def _add_image(self, p):
        f, _ = QFileDialog.getOpenFileName(self, "Choose an image", "", "Images (*.png *.jpg *.jpeg *.bmp *.gif *.webp)")
        if not f:
            return
        img = QImage(f)
        if img.isNull():
            return
        w = min(220, self._page().rect.width / 2)
        h = w * img.height() / img.width()
        data = Path(f).read_bytes()
        if Path(f).suffix.lower() in (".gif", ".webp", ".bmp"):      # not every viewer reads these in a PDF
            buf = QBuffer()
            buf.open(QIODevice.WriteOnly)
            img.save(buf, "PNG")
            data = bytes(buf.data())
        self._start_float(Floating("image", pymupdf.Rect(p.x - w / 2, p.y - h / 2, p.x + w / 2, p.y + h / 2), data=data))

    def _add_signature(self, p):
        dlg = SignatureDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return
        data = dlg.png()
        if not data:
            return
        img = QImage.fromData(QByteArray(data))
        w = 160
        h = w * img.height() / max(1, img.width())
        self._start_float(Floating("image", pymupdf.Rect(p.x - w / 2, p.y - h / 2, p.x + w / 2, p.y + h / 2), data=data,
                                   signature=True))

    def _delete_selected(self):
        if self.float is not None:
            lifted = self.float.lifted
            self.float = None
            self._show_float()
            if lifted:              # it was already taken off the page: leaving it off deletes it
                self._changed()
            return
        if not self.doc or self.selected_annot is None:
            return
        page = self._page()
        for a in page.annots() or []:
            if a.xref == self.selected_annot:
                self._snapshot()
                page.delete_annot(a)
                break
        self.selected_annot = None
        self.canvas.selected = None
        self._changed()

    # ---------------------------------------------------------------- floating pictures and text

    def _tool_cursor(self):
        return (Qt.ArrowCursor if self.tool == "select" else
                Qt.IBeamCursor if self.tool in ("edit_text", "add_text") else Qt.CrossCursor)

    def _view_to_pdf_rect(self, r: QRectF) -> pymupdf.Rect:
        a, b = self._to_pdf(r.topLeft()), self._to_pdf(r.bottomRight())
        return pymupdf.Rect(a, b).normalize()

    def _start_float(self, f: Floating):
        # keep it on the page
        page = self._page().rect
        r = f.rect
        dx = max(0, page.x0 - r.x0) - max(0, r.x1 - page.x1)
        dy = max(0, page.y0 - r.y0) - max(0, r.y1 - page.y1)
        f.rect = pymupdf.Rect(r.x0 + dx, r.y0 + dy, r.x1 + dx, r.y1 + dy)
        f.make_preview(self.zoom)
        self.float = f
        self.selected_annot = None
        self.canvas.selected = None
        self._show_float()
        self.canvas.setFocus()
        self.hint.setText(SIGN_HINT if f.signature else PLACING_HINT)
        if f.kind == "text":
            self._show_style(f.style)

    def _show_float(self):
        if self.float is None:
            self.canvas.floating = None
            self.canvas.setCursor(self._tool_cursor())
        else:
            self.canvas.floating = (self.float.preview, self._to_view(self.float.rect))
        self.canvas.update()

    def _float_hit(self, pos: QPointF):
        if self.canvas.floating is None:
            return None
        r = self.canvas.floating[1]
        for i, c in enumerate((r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight())):
            if abs(pos.x() - c.x()) <= HANDLE + 3 and abs(pos.y() - c.y()) <= HANDLE + 3:
                return i
        return "move" if r.adjusted(-2, -2, 2, 2).contains(pos) else None

    def _float_drag(self, pos: QPointF):
        start, r0 = self.fstart
        bounds = QRectF(0, 0, self.canvas.width(), self.canvas.height())
        if self.fmode == "move":
            d = pos - start
            r = r0.translated(d)
            # stay on the page
            r.moveLeft(min(max(r.left(), bounds.left() - r.width() * 0.5), bounds.right() - r.width() * 0.5))
            r.moveTop(min(max(r.top(), bounds.top() - r.height() * 0.5), bounds.bottom() - r.height() * 0.5))
        else:
            # resize from the dragged corner; the opposite corner stays put; keep the proportions
            corners = (r0.topLeft(), r0.topRight(), r0.bottomLeft(), r0.bottomRight())
            anchor = corners[3 - self.fmode]
            ratio = r0.width() / max(1.0, r0.height())
            w = max(16.0, abs(pos.x() - anchor.x()))
            h = max(10.0, abs(pos.y() - anchor.y()))
            if w / h > ratio:
                w = h * ratio
            else:
                h = w / ratio
            x0 = anchor.x() - w if pos.x() < anchor.x() else anchor.x()
            y0 = anchor.y() - h if pos.y() < anchor.y() else anchor.y()
            r = QRectF(x0, y0, w, h)
            if self.float.kind == "text":
                base = self.float
                base_h = self._to_view(base.rect).height()
                scale = h / max(1.0, base_h)
                base_size = base.size
                base.size = max(4.0, base_size * scale)
                base.make_preview(self.zoom)
                base.size = base_size
        self.canvas.floating = (self.float.preview, r)
        self.canvas.update()

    def _place(self):
        """Write the floating picture or text into the page."""
        f = self.float
        if f is None or self.doc is None:
            return
        self.float = None
        self._show_float()
        page = self._page()
        if not f.lifted:
            self._snapshot()
        if f.kind == "image" and f.signature:
            targets, err = self._sign_targets()
            if err or not targets:
                targets = [self.cur]
                if err:
                    self.hint.setText(f"Signed this page only: {err}")
            # the same spot as seen on screen on every page, even where a page is turned
            view = f.rect * page.rotation_matrix
            for pno in targets:
                pg = self.doc[pno]
                r = (view * pg.derotation_matrix).normalize()
                # keep it on smaller pages
                box = (pg.rect * pg.derotation_matrix).normalize()
                dx = max(0, box.x0 - r.x0) - max(0, r.x1 - box.x1)
                dy = max(0, box.y0 - r.y0) - max(0, r.y1 - box.y1)
                pg.insert_image(pymupdf.Rect(r.x0 + dx, r.y0 + dy, r.x1 + dx, r.y1 + dy), stream=f.data,
                                keep_proportion=False)
            self.dirty = True
            self._render()
            for pno in targets:
                it = self.thumbs.item(pno)
                if it:
                    pm = QPixmap.fromImage(self._thumb_image(pno))
                    pm.setDevicePixelRatio(2)
                    it.setIcon(pm)
            if not (err and targets == [self.cur]):
                self._set_hint()
            return
        if f.kind == "image":
            page.insert_image(f.rect, stream=f.data, keep_proportion=False)
        else:
            # the text box may have been resized: its height sets the font size
            w0, h0 = text_box(f.text, f.size, f.style)
            size = f.size * (f.rect.height / max(1.0, h0))
            write_text(page, pymupdf.Point(f.rect.x0, f.rect.y0 + size * 0.82), f.text, f.style, size=size,
                       rotate=page.rotation)
        self._set_hint()
        self._changed()

    def _cancel_float(self):
        f = self.float
        if f is None:
            return
        self.float = None
        self._show_float()
        if f.lifted and self.undo_stack:
            self.doc = pymupdf.open("pdf", self.undo_stack.pop())     # put the picture back where it was
            self._rebuild_thumbs()
            self._render()
        self._set_hint()

    def _set_hint(self):
        self.hint.setText(next(t[3] for t in TOOLS if t[0] == self.tool))

    def _image_at(self, p: pymupdf.Point):
        """A picture on the page under the point that can be picked up (upright, used only here)."""
        page = self._page()
        try:
            infos = page.get_image_info(xrefs=True)
        except Exception:
            return None
        for info in reversed(infos):            # topmost first
            xref = info.get("xref") or 0
            bbox = pymupdf.Rect(info["bbox"])
            t = info.get("transform") or (1, 0, 0, 1, 0, 0)
            if xref <= 0 or not bbox.contains(p) or abs(t[1]) > 1e-3 or abs(t[2]) > 1e-3:
                continue
            if (info.get("width") or 0) <= 1 and (info.get("height") or 0) <= 1:
                continue                         # what's left of a picture that was taken off
            if bbox.width >= page.rect.width * 0.95 and bbox.height >= page.rect.height * 0.95:
                continue                         # a scanned page, not a picture on it
            if sum(1 for i in infos if i.get("xref") == xref) != 1:
                continue
            if any(xref in (im[0] for im in self.doc[k].get_images(full=True))
                   for k in range(self.doc.page_count) if k != self.cur):
                continue
            return xref, bbox
        return None

    def _lift_image(self, p: pymupdf.Point) -> bool:
        found = self._image_at(p)
        if found is None:
            return False
        xref, bbox = found
        try:
            pix = pymupdf.Pixmap(self.doc, xref)
            smask = self.doc.extract_image(xref).get("smask") or 0
            if pix.colorspace and pix.colorspace.n not in (1, 3):
                pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
            if smask:
                pix = pymupdf.Pixmap(pix, pymupdf.Pixmap(self.doc, smask))
            data = pix.tobytes("png")
        except Exception:
            return False
        self._snapshot()
        self._page().delete_image(xref)
        self._render()
        self._start_float(Floating("image", bbox, data=data, lifted=True))
        return True

    # ---------------------------------------------------------------- page actions

    def _rotate(self):
        if not self.doc:
            return
        self._end_inline(commit=True)
        self._place()
        self._snapshot()
        page = self._page()
        page.set_rotation((page.rotation + 90) % 360)
        self._changed()

    def _insert_blank(self):
        if not self.doc:
            return
        self._end_inline(commit=True)
        self._place()
        self._snapshot()
        r = self._page().rect
        self.doc.new_page(pno=self.cur + 1, width=r.width, height=r.height)
        self.cur += 1
        self._rebuild_thumbs()
        self._changed()

    def _extract(self):
        if not self.doc:
            return
        self._end_inline(commit=True)
        self._place()
        target, _ = QFileDialog.getSaveFileName(self, "Save page as", str(Path(self.path).with_name(
            f"{Path(self.path).stem}_page{self.cur + 1}.pdf")), "PDF (*.pdf)")
        if target:
            one = pymupdf.open()
            one.insert_pdf(self.doc, from_page=self.cur, to_page=self.cur)
            one.save(target)
            self.saved.emit(target)

    def _delete_page(self):
        if not self.doc:
            return
        self._end_inline(commit=True)
        self._place()
        if self.doc.page_count == 1:
            QMessageBox.information(self, "Delete page", "A PDF needs at least one page.")
            return
        self._snapshot()
        self.doc.delete_page(self.cur)
        self.cur = min(self.cur, self.doc.page_count - 1)
        self._rebuild_thumbs()
        self._changed()
