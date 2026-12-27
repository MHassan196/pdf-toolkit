"""Reusable widgets: toggle switch, segmented control, drop zone, tool card, file grid."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pymupdf
from PySide6.QtCore import QItemSelectionModel, QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QListView, QListWidget, QListWidgetItem, QPushButton, QSizePolicy, QVBoxLayout,
                               QWidget)

from ..core import IMAGE_EXT, OFFICE_EXT
from . import icons, theme
from ..core.docx_render import WORD_PREVIEW_EXT
from .worker import word_preview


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


def button(text: str = "", name: str | None = None, icon: str | None = None, color: str | None = None,
           tip: str | None = None) -> QPushButton:
    b = QPushButton(text)
    if name:
        b.setObjectName(name)
    if icon:
        if color is None:
            color = "white" if name in ("Primary", "PrimarySmall") else theme.DANGER if name == "Danger" \
                else theme.TEXT_SOFT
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
    p.fillPath(path_, QColor(theme.CANVAS))
    ext = Path(path).suffix.lower()
    img = None
    pad = min(24, int(w * 0.16))
    try:
        if ext in IMAGE_EXT:
            img = QImage(path)
        elif ext == ".pdf" or ext in WORD_PREVIEW_EXT:
            doc = pymupdf.open("pdf", Path(path).read_bytes()) if ext == ".pdf" else word_preview(path)
            if doc is not None and not doc.needs_pass and doc.page_count:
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
        p.setBrush(QColor(theme.ACCENT if self.isChecked() else "#D0D5DD"))
        p.drawRoundedRect(QRectF(x, y, tw, th), 10, 10)
        p.setBrush(QColor("white"))
        kx = x + (17 if self.isChecked() else 3)
        p.drawEllipse(QRectF(kx, y + 3, 14, 14))
        if self.hasFocus():
            p.setPen(QColor(theme.ACCENT))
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
        self.setCursor(Qt.PointingHandCursor)
        big = bool(sub) and height >= 150
        lay = QVBoxLayout(self) if sub else QHBoxLayout(self)
        lay.setAlignment(Qt.AlignCenter)
        lay.setSpacing(10 if sub else 12)
        ic = QLabel()
        size = 52 if big else 40
        ic.setFixedSize(size, size)
        ic.setAlignment(Qt.AlignCenter)
        ic.setPixmap(icons.pixmap("upload", theme.ACCENT, 24 if big else 20, 2.0))
        ic.setStyleSheet(f"background: {theme.ACCENT_SOFT}; border-radius: {size // 2}px;")
        lay.addWidget(ic, 0, Qt.AlignCenter)
        row = QHBoxLayout()
        row.setSpacing(5)
        row.setAlignment(Qt.AlignCenter)
        t = label(text, "Sub")
        t.setStyleSheet(f"font-family: {theme.HEAD}; font-size: {15 if big else 14}px; font-weight: 500; "
                        f"color: {theme.TEXT};")
        row.addWidget(t)
        link = button("browse", "Link")
        link.setStyleSheet(f"font-family: {theme.HEAD}; font-size: {15 if big else 14}px;")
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

# one accent for every category: colour means "you can act on this", not "which group"
CATEGORY_COLORS = {c: theme.ACCENT for c in ("Convert", "Organize", "Edit & sign", "Watermark", "Security", "OCR")}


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


def icon_tile(icon_name: str, color: str = theme.ACCENT, size: int = 40, icon_size: int = 20) -> QLabel:
    tile = QLabel()
    tile.setFixedSize(size, size)
    tile.setAlignment(Qt.AlignCenter)
    tile.setPixmap(icons.pixmap(icon_name, theme.ACCENT, icon_size, 1.9))
    tile.setStyleSheet(f"background: {theme.ACCENT_SOFT}; border-radius: {size // 4}px;")
    return tile


class ToolCard(QPushButton):
    """A tool on the home grid: icon tile, name and a one-line description, stacked."""

    def __init__(self, icon_name: str, title: str, desc: str, category: str = "", compact: bool = False,
                 parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(76 if compact else 122)
        self.setMinimumWidth(200)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName(f"{title}: {desc}")
        self.setToolTip(desc)
        ic = icon_tile(icon_name, size=40 if not compact else 38)
        t = ElidedLabel(title)
        t.setStyleSheet(f"font-family: {theme.HEAD}; font-size: 14px; font-weight: 600; color: {theme.TEXT};")
        d = QLabel(desc) if not compact else ElidedLabel(desc, "Desc")
        d.setObjectName("Desc")
        if not compact:
            d.setWordWrap(True)
            d.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        if compact:
            lay = QHBoxLayout(self)
            lay.setContentsMargins(14, 0, 14, 0)
            lay.setSpacing(12)
            lay.addWidget(ic)
            col = QVBoxLayout()
            col.setSpacing(2)
            col.addStretch(1)
            col.addWidget(t)
            col.addWidget(d)
            col.addStretch(1)
            lay.addLayout(col, 1)
        else:
            lay = QVBoxLayout(self)
            lay.setContentsMargins(18, 16, 18, 12)
            lay.setSpacing(0)
            lay.addWidget(ic)
            lay.addSpacing(12)
            lay.addWidget(t)
            lay.addSpacing(3)
            lay.addWidget(d, 1)
        for w in (ic, t, d):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)


# ------------------------------------------------------------------ drag to reorder

class ReorderDrag:
    """Smooth drag-to-reorder for icon-mode list widgets. Qt's own InternalMove in icon mode snaps cards
    about and drops them in odd places; this keeps the cards in their grid, shows the dragged card under
    the cursor, marks the drop point with a bar, scrolls near the edges and moves on release."""

    def init_reorder(self, enabled: bool):
        self._reorder = enabled
        self._press = None          # (pos, row) of a press that may become a drag
        self._drag_rows: list[int] = []
        self._drag_pos = None
        self._drop_at = None        # insertion index while dragging
        self._ghost = None
        self._scroll = QTimer(self, interval=16, timeout=self._autoscroll)
        if enabled:
            self.setMovement(QListView.Static)

    def mousePressEvent(self, e):
        it = self.itemAt(e.position().toPoint())
        if self._reorder and it is not None and e.button() == Qt.LeftButton:
            self._press = (e.position().toPoint(), self.row(it))
            # pressing on an item that's already part of a selection keeps the selection, so several
            # can be dragged together; a plain click without dragging selects just that one
            if it.isSelected() and not (e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier)):
                return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if not self._reorder or self._press is None or not (e.buttons() & Qt.LeftButton):
            return super().mouseMoveEvent(e)
        pos = e.position().toPoint()
        if not self._drag_rows:
            if (pos - self._press[0]).manhattanLength() < 8:
                return
            row = self._press[1]
            if not self.item(row).isSelected():
                self.clearSelection()
                self.item(row).setSelected(True)
            self._drag_rows = sorted(self.row(i) for i in self.selectedItems())
            self._ghost = self._make_ghost(row, len(self._drag_rows))
            self.setCursor(Qt.ClosedHandCursor)
            self._scroll.start()
        self._drag_pos = pos
        self._drop_at = self._insert_index(pos)
        self.viewport().update()

    def mouseReleaseEvent(self, e):
        if self._reorder and self._drag_rows:
            target, rows = self._drop_at, self._drag_rows
            self._end_drag()
            if target is not None:
                self._move_rows(rows, target)
            return
        if self._reorder and self._press is not None and e.button() == Qt.LeftButton:
            it = self.item(self._press[1])
            if it is not None and it.isSelected() and not (e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier)):
                self.clearSelection()           # a click (not a drag) on a selected item selects only it
                it.setSelected(True)
                self.setCurrentItem(it)
        self._press = None
        super().mouseReleaseEvent(e)

    def _end_drag(self):
        self._press = None
        self._drag_rows = []
        self._drag_pos = None
        self._drop_at = None
        self._ghost = None
        self._scroll.stop()
        self.unsetCursor()
        self.viewport().update()

    def _cancel_drag(self):
        if self._drag_rows:
            self._end_drag()

    def _insert_index(self, pos) -> int:
        """Before the card under the cursor, or after it when the cursor is on its right half. Between
        rows, the nearest card on that row decides."""
        n = self.count()
        if not n:
            return 0
        best, best_d = None, None
        for i in range(n):
            r = self.visualItemRect(self.item(i))
            if r.top() - 4 <= pos.y() <= r.bottom() + 4:
                d = 0 if r.left() <= pos.x() <= r.right() else min(abs(pos.x() - r.left()), abs(pos.x() - r.right()))
                if best_d is None or d < best_d:
                    best, best_d = i, d
        if best is None:                      # above the first row or below the last
            first = self.visualItemRect(self.item(0))
            return 0 if pos.y() < first.top() else n
        r = self.visualItemRect(self.item(best))
        return best + (1 if pos.x() > r.center().x() else 0)

    def _move_rows(self, rows: list[int], target: int):
        if not rows:
            return
        if rows == list(range(rows[0], rows[0] + len(rows))) and rows[0] <= target <= rows[-1] + 1:
            return                            # dropped right where it already is
        before = sum(1 for r in rows if r < target)
        items = [self.takeItem(r) for r in sorted(rows, reverse=True)][::-1]
        at = target - before
        for k, it in enumerate(items):
            self.insertItem(at + k, it)
        self.clearSelection()
        for it in items:
            it.setSelected(True)
        self.setCurrentItem(items[0], QItemSelectionModel.NoUpdate)
        self.scrollToItem(items[0])
        self.viewport().update()
        self.changed.emit()

    def move_selected(self, step: int):
        rows = sorted(self.row(i) for i in self.selectedItems())
        if not rows:
            return
        target = rows[0] - 1 if step < 0 else rows[-1] + 2
        if 0 <= target <= self.count():
            self._move_rows(rows, target)

    def _autoscroll(self):
        if self._drag_pos is None:
            return
        y, h = self._drag_pos.y(), self.viewport().height()
        edge = 56
        speed = -((edge - y) / edge) * 18 if y < edge else ((y - (h - edge)) / edge) * 18 if y > h - edge else 0
        if speed:
            sb = self.verticalScrollBar()
            sb.setValue(sb.value() + int(speed))
            self._drop_at = self._insert_index(self._drag_pos)
            self.viewport().update()

    def _make_ghost(self, row: int, count: int) -> QPixmap:
        """A picture of the card that follows the cursor (with a count when several move)."""
        pm = self.viewport().grab(self.visualItemRect(self.item(row)))
        if count > 1:
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)
            w = pm.width() / pm.devicePixelRatio()
            badge = QRectF(w - 40, 4, 32, 24)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.ACCENT))
            p.drawRoundedRect(badge, 12, 12)
            f = QFont(self.font())
            f.setPixelSize(12)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor("white"))
            p.drawText(badge, Qt.AlignCenter, str(count))
            p.end()
        return pm

    def paintEvent(self, e):
        super().paintEvent(e)
        if not self._drag_rows or self._drag_pos is None:
            return
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.Antialiasing)
        # the dragged cards leave a dashed outline behind
        for r_ in self._drag_rows:
            r = QRectF(self.visualItemRect(self.item(r_))).adjusted(6, 6, -6, -6)
            p.setPen(QPen(QColor(theme.BORDER_STRONG), 1.4, Qt.DashLine))
            p.setBrush(QColor(theme.CANVAS))
            p.drawRoundedRect(r, 10, 10)
        if self._drop_at is not None and self.count():
            if self._drop_at < self.count():
                r = self.visualItemRect(self.item(self._drop_at))
                x = r.left() + 2
            else:
                r = self.visualItemRect(self.item(self.count() - 1))
                x = r.right() - 2
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.ACCENT))
            p.drawRoundedRect(QRectF(x - 2, r.top() + 10, 4, r.height() - 20), 2, 2)
            p.drawEllipse(QRectF(x - 5, r.top() + 4, 10, 10))
            p.drawEllipse(QRectF(x - 5, r.bottom() - 14, 10, 10))
        if self._ghost is not None:
            gw = self._ghost.width() / self._ghost.devicePixelRatio()
            p.setOpacity(0.9)
            p.drawPixmap(QPoint(int(self._drag_pos.x() - gw / 2), self._drag_pos.y() - 40), self._ghost)
        p.end()


# ------------------------------------------------------------------ file grid

class FileGrid(ReorderDrag, QListWidget):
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
        self.setMovement(QListView.Static)
        self.setDragDropMode(QListWidget.DropOnly)      # files from Explorer; reordering is our own drag
        self.setAcceptDrops(True)
        self.init_reorder(reorder)
        self.setSelectionMode(QListWidget.ExtendedSelection)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.ElideMiddle)
        self.setUniformItemSizes(True)
        self.setSpacing(4)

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
            e.ignore()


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
