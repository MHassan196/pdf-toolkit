"""Reusable widgets: toggle switch, segmented control, drop zone, tool card, file grid."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pymupdf
from PySide6.QtCore import QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QListView, QListWidget, QListWidgetItem, QPushButton, QSizePolicy, QVBoxLayout,
                               QWidget)

from ..core import IMAGE_EXT, OFFICE_EXT
from . import icons, theme


# ------------------------------------------------------------------ helpers

def label(text: str = "", name: str | None = None, wrap: bool = False) -> QLabel:
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


def hline() -> QFrame:
    f = QFrame()
    f.setObjectName("Line")
    return f


def button(text: str = "", name: str | None = None, icon: str | None = None, color: str = theme.TEXT_SOFT,
           tip: str | None = None) -> QPushButton:
    b = QPushButton(text)
    if name:
        b.setObjectName(name)
    if icon:
        b.setIcon(icons.icon(icon, color, 16))
        b.setIconSize(QSize(16, 16))
    if tip:
        b.setToolTip(tip)
        b.setAccessibleName(tip)
    b.setCursor(Qt.PointingHandCursor)
    return b


def open_path(path: str):
    try:
        os.startfile(path)  # noqa: S606 - opens with the user's default app
    except OSError:
        pass


def show_in_folder(path: str):
    p = Path(path)
    if p.is_file():
        subprocess.Popen(["explorer", "/select,", str(p)])
    else:
        open_path(str(p if p.exists() else p.parent))


def file_dialog_filter(accepts: set[str]) -> str:
    exts = " ".join(f"*{e}" for e in sorted(accepts))
    return f"Supported files ({exts});;All files (*.*)"


def pick_files(parent, accepts: set[str], multi=True) -> list[str]:
    f = file_dialog_filter(accepts)
    if multi:
        files, _ = QFileDialog.getOpenFileNames(parent, "Choose files", "", f)
        return files
    file, _ = QFileDialog.getOpenFileName(parent, "Choose a file", "", f)
    return [file] if file else []


# ------------------------------------------------------------------ thumbnails

def render_thumb(path: str, w: int = 130, h: int = 165) -> QPixmap:
    """A card-sized picture of the file's first page on a dark tile."""
    tile = QPixmap(w * 2, h * 2)
    tile.setDevicePixelRatio(2)
    tile.fill(Qt.transparent)
    p = QPainter(tile)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    path_ = QPainterPath()
    path_.addRoundedRect(QRectF(0, 0, w, h), 7, 7)
    p.fillPath(path_, QColor(theme.RAISED))
    ext = Path(path).suffix.lower()
    img = None
    pad = min(24, int(w * 0.16))
    try:
        if ext in IMAGE_EXT:
            img = QImage(path)
        elif ext == ".pdf":
            doc = pymupdf.open("pdf", Path(path).read_bytes())
            if not doc.needs_pass and doc.page_count:
                page = doc[0]
                zoom = min((w - pad) * 2 / page.rect.width, (h - pad) * 2 / page.rect.height)
                pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
    except Exception:
        img = None
    if img is not None and not img.isNull():
        img = img.scaled(int((w - pad) * 2), int((h - pad) * 2), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        iw, ih = img.width() / 2, img.height() / 2
        p.drawImage(QRectF((w - iw) / 2, (h - ih) / 2, iw, ih), img)
    else:
        kind = "PDF" if ext == ".pdf" else ext.lstrip(".").upper()[:4]
        isz = max(14, min(34, int(w * 0.4)))
        pm = icons.pixmap("lock" if ext == ".pdf" else "file-text", theme.SUB, isz)
        p.drawPixmap(int(w / 2 - isz / 2), int(h / 2 - isz * 0.9 if w > 60 else h / 2 - isz / 2), pm)
        p.setPen(QColor(theme.SUB))
        f = QFont()
        f.setPixelSize(11)
        f.setBold(True)
        p.setFont(f)
        if w > 60:
            p.drawText(QRectF(0, h / 2 + 12, w, 20), Qt.AlignCenter, "Locked" if ext == ".pdf" else kind)
    p.end()
    return tile


# ------------------------------------------------------------------ toggle switch

class Toggle(QAbstractButton):
    def __init__(self, text: str = "", checked: bool = False, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(40)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self):
        return QSize(200, 40)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QColor(theme.TEXT_SOFT if self.isEnabled() else theme.MUTED))
        p.drawText(self.rect().adjusted(0, 0, -44, 0), Qt.AlignVCenter | Qt.AlignLeft | Qt.TextWordWrap, self.text())
        tw, th = 34, 20
        x, y = self.width() - tw, (self.height() - th) / 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.ACCENT if self.isChecked() else "#2E333C"))
        p.drawRoundedRect(QRectF(x, y, tw, th), 10, 10)
        p.setBrush(QColor("white"))
        kx = x + (17 if self.isChecked() else 3)
        p.drawEllipse(QRectF(kx, y + 3, 14, 14))
        if self.hasFocus():
            p.setPen(QColor("#565D69"))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(x - 2, y - 2, tw + 4, th + 4), 12, 12)


# ------------------------------------------------------------------ segmented control

class Segmented(QFrame):
    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], value: str | None = None, parent=None):
        """options: [(value, label)]"""
        super().__init__(parent)
        self.setObjectName("SegFrame")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self._buttons = {}
        for v, text in options:
            b = QPushButton(text)
            b.setObjectName("Seg")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, v=v: self.changed.emit(v))
            self.group.addButton(b)
            lay.addWidget(b)
            self._buttons[v] = b
        self.set_value(value or options[0][0])

    def value(self) -> str:
        for v, b in self._buttons.items():
            if b.isChecked():
                return v
        return ""

    def set_value(self, v: str):
        if v in self._buttons:
            self._buttons[v].setChecked(True)


# ------------------------------------------------------------------ choice list

class ChoiceList(QFrame):
    """Vertical list of options with a short explanation each (for choices that need words)."""
    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str, str]], value: str | None = None, parent=None):
        """options: [(value, title, explanation)]"""
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.group = QButtonGroup(self)
        self._buttons = {}
        for v, title, expl in options:
            b = QPushButton()
            b.setObjectName("Choice")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            bl = QVBoxLayout(b)
            bl.setContentsMargins(14, 8, 12, 8)
            bl.setSpacing(1)
            t = QLabel(title)
            t.setStyleSheet("font-weight: 600;")
            d = QLabel(expl)
            d.setObjectName("Desc")
            for w in (t, d):
                w.setAttribute(Qt.WA_TransparentForMouseEvents)
                bl.addWidget(w)
            b.clicked.connect(lambda _=False, v=v: self.changed.emit(v))
            self.group.addButton(b)
            lay.addWidget(b)
            self._buttons[v] = b
        self.set_value(value or options[0][0])

    def value(self) -> str:
        for v, b in self._buttons.items():
            if b.isChecked():
                return v
        return ""

    def set_value(self, v: str):
        if v in self._buttons:
            self._buttons[v].setChecked(True)


# ------------------------------------------------------------------ drop zone

def _local_files(mime) -> list[str]:
    return [u.toLocalFile() for u in mime.urls() if u.isLocalFile() and Path(u.toLocalFile()).is_file()]


class DropZone(QFrame):
    files_dropped = Signal(list)
    browse = Signal()

    def __init__(self, text: str, sub: str = "", height: int = 96, parent=None):
        super().__init__(parent)
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(height)
        lay = QHBoxLayout(self) if not sub else QVBoxLayout(self)
        lay.setAlignment(Qt.AlignCenter)
        lay.setSpacing(12)
        ic = QLabel()
        ic.setPixmap(icons.pixmap("upload", theme.SUB, 26 if sub else 22))
        ic.setAlignment(Qt.AlignCenter)
        lay.addWidget(ic)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.setAlignment(Qt.AlignCenter)
        t = label(text, "Sub")
        t.setStyleSheet(f"font-size: 14px; color: {theme.TEXT_SOFT};")
        row.addWidget(t)
        link = button("browse", "Link")
        link.clicked.connect(self.browse.emit)
        row.addWidget(link)
        lay.addLayout(row)
        if sub:
            s = label(sub, "Muted")
            s.setAlignment(Qt.AlignCenter)
            lay.addWidget(s)

    def mousePressEvent(self, e):
        self.browse.emit()

    def _hover(self, on):
        self.setProperty("hover", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, e):
        if _local_files(e.mimeData()):
            e.acceptProposedAction()
            self._hover(True)

    def dragLeaveEvent(self, e):
        self._hover(False)

    def dropEvent(self, e):
        self._hover(False)
        files = _local_files(e.mimeData())
        if files:
            self.files_dropped.emit(files)


# ------------------------------------------------------------------ tool card

CATEGORY_COLORS = {"Convert": "#6FA8FF", "Organize": "#5ED3A0", "Edit & sign": "#C792EA",
                   "Watermark": "#4DD0E1", "Security": "#F2C14E", "OCR": "#F07A72"}


class ElidedLabel(QLabel):
    """A one-line label that shortens itself with … instead of being cut off."""

    def __init__(self, text="", name=None):
        super().__init__()
        self._full = text
        if name:
            self.setObjectName(name)
        self.setMinimumWidth(10)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setToolTip(text)

    def setText(self, text):
        self._full = text
        self.setToolTip(text)
        self._apply()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._apply()

    def _apply(self):
        QLabel.setText(self, self.fontMetrics().elidedText(self._full, Qt.ElideRight, max(10, self.width())))


def icon_tile(icon_name: str, color: str, size: int = 40, icon_size: int = 20) -> QLabel:
    tile = QLabel()
    tile.setFixedSize(size, size)
    tile.setAlignment(Qt.AlignCenter)
    tile.setPixmap(icons.pixmap(icon_name, color, icon_size, 2.0))
    c = QColor(color)
    tile.setStyleSheet(f"background: rgba({c.red()},{c.green()},{c.blue()},0.13); border-radius: {size // 4}px;")
    return tile


class ToolCard(QPushButton):
    def __init__(self, icon_name: str, title: str, desc: str, category: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(76)
        self.setMinimumWidth(220)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName(f"{title}: {desc}")
        self.setToolTip(desc)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 0, 14, 0)
        lay.setSpacing(14)
        ic = icon_tile(icon_name, CATEGORY_COLORS.get(category, theme.ACCENT_TEXT))
        lay.addWidget(ic)
        col = QVBoxLayout()
        col.setSpacing(3)
        col.setContentsMargins(0, 0, 0, 0)
        t = ElidedLabel(title)
        t.setStyleSheet("font-size: 14px; font-weight: 600;")
        d = ElidedLabel(desc, "Desc")
        col.addStretch(1)
        col.addWidget(t)
        col.addWidget(d)
        col.addStretch(1)
        lay.addLayout(col, 1)
        for w in (ic, t, d):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)


# ------------------------------------------------------------------ file grid

class FileGrid(QListWidget):
    """Card grid of files. Drag cards to reorder; drop files from Explorer to add them."""
    files_dropped = Signal(list)
    changed = Signal()

    def __init__(self, reorder: bool = True, parent=None):
        super().__init__(parent)
        self.setObjectName("FileGrid")
        self.setViewMode(QListView.IconMode)
        self.setIconSize(QSize(130, 165))
        self.setGridSize(QSize(170, 238))
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Snap if reorder else QListView.Static)
        self.setDragDropMode(QListWidget.InternalMove if reorder else QListWidget.NoDragDrop)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setAcceptDrops(True)
        self.setSelectionMode(QListWidget.ExtendedSelection)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.ElideMiddle)
        self.setUniformItemSizes(True)
        self.setSpacing(4)
        self.model().rowsMoved.connect(lambda *_: self.changed.emit())

    def add_file(self, path: str, meta: str):
        name = Path(path).name
        item = QListWidgetItem(QIcon(render_thumb(path)), f"{name}\n{meta}")
        item.setData(Qt.UserRole, path)
        item.setToolTip(path)
        item.setSizeHint(QSize(160, 228))
        item.setTextAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.addItem(item)

    def files(self) -> list[str]:
        return [self.item(i).data(Qt.UserRole) for i in range(self.count())]

    def remove_selected(self):
        for item in self.selectedItems():
            self.takeItem(self.row(item))
        self.changed.emit()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.remove_selected()
        else:
            super().keyPressEvent(e)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        if e.mimeData().hasUrls():
            files = _local_files(e.mimeData())
            if files:
                self.files_dropped.emit(files)
            e.acceptProposedAction()
        else:
            super().dropEvent(e)
            self.changed.emit()


def file_kind(path: str) -> str:
    ext = Path(path).suffix.lower()
    if ext == ".pdf":
        return "pdf"
    if ext in IMAGE_EXT:
        return "image"
    if ext in OFFICE_EXT:
        return "office"
    return "other"


def center_of(widget: QWidget) -> QPoint:
    return widget.mapToGlobal(widget.rect().center())
