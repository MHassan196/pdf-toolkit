"""Page thumbnails: preview, pick, split, reorder and rotate pages of a PDF."""
from __future__ import annotations

from pathlib import Path

import pymupdf
from PySide6.QtCore import QEvent, QItemSelectionModel, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QImage, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QShortcut,
                           QTransform)
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout, QLabel, QListView, QListWidget,
                               QListWidgetItem, QSizePolicy, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
                               QVBoxLayout, QWidget)

from ..core import IMAGE_EXT
from . import theme
from .widgets import ReorderDrag, button, label
from ..core.docx_render import WORD_PREVIEW_EXT
from .worker import word_preview

THUMB_W, THUMB_H = 118, 152          # page picture area
CELL_W, CELL_H = 150, 206             # whole card
# split groups need telling apart: a calm set of hues at the same strength, indigo first
GROUP_COLORS = ["#4F46E5", "#0E9384", "#DC6803", "#C11574", "#0086C9", "#7A5AF8", "#079455", "#B54708"]

R_PAGE, R_ROT, R_CHECK, R_DEL, R_GROUP, R_CUT = range(Qt.UserRole + 1, Qt.UserRole + 7)


def open_doc(path: str) -> pymupdf.Document | None:
    try:
        p = Path(path)
        if p.suffix.lower() in IMAGE_EXT:
            img = pymupdf.open(str(p))
            return pymupdf.open("pdf", img.convert_to_pdf())
        if p.suffix.lower() in WORD_PREVIEW_EXT:
            return word_preview(str(p))
        doc = pymupdf.open("pdf", p.read_bytes())
        return None if doc.needs_pass else doc
    except Exception:
        return None


def page_image(doc: pymupdf.Document, pno: int, box_w: float, box_h: float, scale: float = 2.0) -> QImage:
    page = doc[pno]
    zoom = min(box_w * scale / page.rect.width, box_h * scale / page.rect.height)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    return QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()


class PageDelegate(QStyledItemDelegate):
    """Draws one page card: picture (rotated as it will be saved), number, tick, group colour, cut mark."""

    def __init__(self, grid: "PageGrid"):
        super().__init__(grid)
        self.grid = grid

    def sizeHint(self, option, index):
        return QSize(CELL_W, CELL_H)

    def paint(self, p: QPainter, option, index):
        g = self.grid
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(option.rect).adjusted(6, 6, -6, -6)
        selected = bool(option.state & QStyle.State_Selected) and g.mode == "organize"
        hover = bool(option.state & QStyle.State_MouseOver)
        checked = index.data(R_CHECK)
        deleted = index.data(R_DEL)
        group = index.data(R_GROUP)
        pno = index.data(R_PAGE)

        # card
        path = QPainterPath()
        path.addRoundedRect(r, 10, 10)
        bg = QColor(theme.ACCENT_SOFT if selected else "#FAFBFC" if hover else theme.SURFACE)
        p.fillPath(path, bg)
        border = QColor(theme.BORDER)
        if g.mode == "select" and checked:
            border = QColor(theme.ACCENT)
        if selected:
            border = QColor(theme.ACCENT)
        if group is not None and g.mode == "split":
            border = QColor(GROUP_COLORS[group % len(GROUP_COLORS)])
        p.setPen(QPen(border, 2 if border.name() != QColor(theme.BORDER).name() else 1))
        p.drawPath(path)

        # picture
        img = g.thumbs.get(pno)
        area = QRectF(r.x() + (r.width() - THUMB_W) / 2, r.y() + 10, THUMB_W, THUMB_H)
        if img is not None:
            rot = index.data(R_ROT) or 0
            if rot:
                img = img.transformed(QTransform().rotate(rot), Qt.SmoothTransformation)
            s = min(area.width() / img.width(), area.height() / img.height())
            w, h = img.width() * s, img.height() * s
            target = QRectF(area.x() + (area.width() - w) / 2, area.y() + (area.height() - h) / 2, w, h)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(16, 24, 40, 28))
            p.drawRoundedRect(target.adjusted(0, 2, 2, 3), 2, 2)
            p.drawImage(target, img)
            if deleted or (g.mode == "select" and not checked):
                p.fillRect(target, QColor(244, 246, 250, 170))
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.SELECTED))
            p.drawRoundedRect(area.adjusted(14, 8, -14, -8), 3, 3)

        # label under the picture
        f = QFont(option.font)
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(QColor(theme.SUB if not deleted else theme.MUTED))
        text = f"Page {pno + 1}"
        rot = index.data(R_ROT) or 0
        if rot:
            text += f"  ·  {rot}°"
        if group is not None and g.mode == "split":
            text = f"File {group + 1}  ·  p{pno + 1}"
        p.drawText(QRectF(r.x(), r.bottom() - 30, r.width(), 22), Qt.AlignCenter, text)

        # tick (select mode)
        if g.mode == "select":
            c = QRectF(r.right() - 30, r.y() + 8, 22, 22)
            p.setPen(QPen(QColor("white" if checked else theme.BORDER_STRONG), 1.5))
            p.setBrush(QColor(theme.ACCENT) if checked else QColor(255, 255, 255, 235))
            p.drawEllipse(c)
            if checked:
                p.setPen(QPen(QColor("white"), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawPolyline([QPoint(int(c.x() + 6), int(c.y() + 11.5)), QPoint(int(c.x() + 9.5), int(c.y() + 15)),
                                QPoint(int(c.x() + 16), int(c.y() + 7.5))])
        if deleted:
            badge = QRectF(r.x() + (r.width() - 70) / 2, area.center().y() - 12, 70, 24)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.DANGER))
            p.drawRoundedRect(badge, 12, 12)
            p.setPen(QColor("white"))
            p.drawText(badge, Qt.AlignCenter, "Removed")
        # split mark: a new file starts at this page
        if g.mode == "split" and index.data(R_CUT):
            p.setPen(QPen(QColor(GROUP_COLORS[(group or 0) % len(GROUP_COLORS)]), 3))
            p.drawLine(QPoint(int(r.x() - 4), int(r.y() + 10)), QPoint(int(r.x() - 4), int(r.bottom() - 10)))
        p.restore()


class PageGrid(ReorderDrag, QListWidget):
    """Thumbnails of every page. mode: view | select | split | organize."""
    changed = Signal()
    opened = Signal(int)        # page double-clicked (0-based)

    def __init__(self, mode: str = "view", parent=None):
        super().__init__(parent)
        self.setObjectName("PageGrid")
        self.mode = mode
        self.doc = None
        self.path = ""
        self.thumbs: dict[int, QImage] = {}
        self._queue: list[int] = []
        self._timer = QTimer(self, interval=0, timeout=self._render_some)
        self._last_click = None
        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setUniformItemSizes(True)
        self.setGridSize(QSize(CELL_W + 4, CELL_H + 4))
        self.setSpacing(0)
        self.setMouseTracking(True)
        self.setItemDelegate(PageDelegate(self))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(24)
        self.init_reorder(mode == "organize")
        if mode == "organize":
            self.setSelectionMode(QAbstractItemView.ExtendedSelection)
            self.setMovement(QListView.Static)
            self.setDragDropMode(QAbstractItemView.NoDragDrop)
        else:
            self.setSelectionMode(QAbstractItemView.NoSelection)
            self.setMovement(QListView.Static)
            self.setDragDropMode(QAbstractItemView.NoDragDrop)
        self.itemDoubleClicked.connect(lambda it: self.opened.emit(it.data(R_PAGE)))
        if mode == "organize":
            QShortcut(QKeySequence.Delete, self, activated=self.toggle_delete)
            QShortcut(QKeySequence("Ctrl+Left"), self, activated=lambda: self.move_selected(-1))
            QShortcut(QKeySequence("Ctrl+Right"), self, activated=lambda: self.move_selected(1))
            QShortcut(QKeySequence(Qt.Key_Escape), self, activated=self._cancel_drag)

    # ------------------------------------------------------------ loading
    def load(self, path: str) -> int:
        self.clear()
        self.thumbs.clear()
        self.path = path
        self.doc = open_doc(path)
        if self.doc is None:
            return 0
        for i in range(self.doc.page_count):
            it = QListWidgetItem()
            it.setData(R_PAGE, i)
            it.setData(R_ROT, 0)
            it.setData(R_CHECK, True)
            it.setData(R_DEL, False)
            it.setData(R_GROUP, None)
            it.setData(R_CUT, False)
            it.setSizeHint(QSize(CELL_W, CELL_H))
            it.setToolTip(f"Page {i + 1}" + ("  ·  double-click to view larger" if self.mode != "organize" else ""))
            flags = Qt.ItemIsEnabled
            if self.mode == "organize":
                flags |= Qt.ItemIsSelectable
            it.setFlags(flags)
            self.addItem(it)
        self._queue = list(range(self.doc.page_count))
        self._timer.start()
        self.changed.emit()
        return self.doc.page_count

    def _render_some(self):
        # pages on screen first
        if not self._queue or self.doc is None:
            self._timer.stop()
            return
        visible = [i for i in self._queue if self.visualItemRect(self._item_for(i)).intersects(self.viewport().rect())]
        batch = (visible or self._queue)[:3]
        for pno in batch:
            try:
                self.thumbs[pno] = page_image(self.doc, pno, THUMB_W, THUMB_H)
            except Exception:
                pass
            self._queue.remove(pno)
        self.viewport().update()

    def _item_for(self, pno):
        for i in range(self.count()):
            if self.item(i).data(R_PAGE) == pno:
                return self.item(i)
        return self.item(0)

    def page_count(self) -> int:
        return self.doc.page_count if self.doc else 0

    # ------------------------------------------------------------ select mode
    def mousePressEvent(self, e):
        it = self.itemAt(e.position().toPoint())
        if self.mode in ("select", "split") and it is not None and e.button() == Qt.LeftButton:
            row = self.row(it)
            if self.mode == "select":
                if e.modifiers() & Qt.ShiftModifier and self._last_click is not None:
                    state = not self.item(row).data(R_CHECK) if row == self._last_click else \
                        self.item(self._last_click).data(R_CHECK)
                    a, b = sorted((row, self._last_click))
                    for i in range(a, b + 1):
                        self.item(i).setData(R_CHECK, state)
                else:
                    it.setData(R_CHECK, not it.data(R_CHECK))
                self._last_click = row
            else:
                if row > 0:
                    it.setData(R_CUT, not it.data(R_CUT))
            self.viewport().update()
            self.changed.emit()
            return
        super().mousePressEvent(e)

    def checked_pages(self) -> list[int]:
        return [self.item(i).data(R_PAGE) for i in range(self.count()) if self.item(i).data(R_CHECK)]

    def set_checked(self, pages: list[int] | None):
        want = set(range(self.count())) if pages is None else set(pages)
        for i in range(self.count()):
            self.item(i).setData(R_CHECK, self.item(i).data(R_PAGE) in want)
        self.viewport().update()
        self.changed.emit()

    def select_pattern(self, kind: str):
        for i in range(self.count()):
            n = self.item(i).data(R_PAGE) + 1
            self.item(i).setData(R_CHECK, {"all": True, "none": False, "odd": n % 2 == 1, "even": n % 2 == 0}[kind])
        self.viewport().update()
        self.changed.emit()

    # ------------------------------------------------------------ split mode
    def cut_points(self) -> list[int]:
        return [self.item(i).data(R_PAGE) for i in range(1, self.count()) if self.item(i).data(R_CUT)]

    def set_cut_points(self, starts: list[int]):
        s = set(starts)
        for i in range(self.count()):
            self.item(i).setData(R_CUT, i > 0 and self.item(i).data(R_PAGE) in s)
        self.viewport().update()

    def set_groups(self, groups: list[list[int]] | None):
        where = {}
        for gi, g in enumerate(groups or []):
            for pno in g:
                where.setdefault(pno, gi)
        for i in range(self.count()):
            self.item(i).setData(R_GROUP, where.get(self.item(i).data(R_PAGE)))
        self.viewport().update()

    # ------------------------------------------------------------ organize mode
    def _targets(self):
        sel = self.selectedItems()
        return sel or [self.item(i) for i in range(self.count())]

    def rotate(self, deg: int, everything: bool = False):
        items = [self.item(i) for i in range(self.count())] if everything else self._targets()
        for it in items:
            it.setData(R_ROT, ((it.data(R_ROT) or 0) + deg) % 360)
        self.viewport().update()
        self.changed.emit()

    def toggle_delete(self):
        sel = self.selectedItems()
        if not sel:
            return
        state = not all(it.data(R_DEL) for it in sel)
        for it in sel:
            it.setData(R_DEL, state)
        self.viewport().update()
        self.changed.emit()

    def reverse(self):
        items = [self.takeItem(0) for _ in range(self.count())]
        for it in reversed(items):
            self.addItem(it)
        self.changed.emit()

    def reset(self):
        rows = sorted((self.takeItem(0) for _ in range(self.count())), key=lambda it: it.data(R_PAGE))
        for it in rows:
            it.setData(R_ROT, 0)
            it.setData(R_DEL, False)
            self.addItem(it)
        self.changed.emit()

    def order(self) -> list[tuple[int, int]]:
        return [(self.item(i).data(R_PAGE), self.item(i).data(R_ROT) or 0)
                for i in range(self.count()) if not self.item(i).data(R_DEL)]

    def is_changed(self) -> bool:
        return self.order() != [(i, 0) for i in range(self.count())]


class PageViewer(QDialog):
    """A larger view of one page, with previous/next."""

    def __init__(self, doc: pymupdf.Document, pno: int, title: str, parent=None):
        super().__init__(parent)
        self.doc, self.pno = doc, pno
        self.setWindowTitle(title)
        self.resize(760, 900)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 16, 16, 16)
        self.view = QLabel()
        self.view.setAlignment(Qt.AlignCenter)
        self.view.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.view.setStyleSheet(f"background: {theme.CANVAS}; border-radius: 10px;")
        v.addWidget(self.view, 1)
        row = QHBoxLayout()
        self.prev = button("Previous", icon="back")
        self.next = button("Next")
        self.info = label("", "Sub")
        self.info.setAlignment(Qt.AlignCenter)
        row.addWidget(self.prev)
        row.addWidget(self.info, 1)
        row.addWidget(self.next)
        v.addLayout(row)
        self.prev.clicked.connect(lambda: self.go(-1))
        self.next.clicked.connect(lambda: self.go(1))
        QShortcut(QKeySequence(Qt.Key_Left), self, activated=lambda: self.go(-1))
        QShortcut(QKeySequence(Qt.Key_Right), self, activated=lambda: self.go(1))
        QTimer.singleShot(0, self.show_page)

    def go(self, d):
        self.pno = max(0, min(self.doc.page_count - 1, self.pno + d))
        self.show_page()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.show_page()

    def show_page(self):
        from PySide6.QtGui import QPixmap
        w, h = max(100, self.view.width() - 24), max(100, self.view.height() - 24)
        ratio = self.devicePixelRatioF()
        img = page_image(self.doc, self.pno, w, h, ratio)
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(ratio)
        self.view.setPixmap(pm)
        self.info.setText(f"Page {self.pno + 1} of {self.doc.page_count}")
        self.prev.setEnabled(self.pno > 0)
        self.next.setEnabled(self.pno < self.doc.page_count - 1)


class PagePicker(QDialog):
    """Pick which pages of one file to use (e.g. for Merge)."""

    def __init__(self, path: str, chosen: list[int] | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Choose pages · {Path(path).name}")
        self.resize(980, 720)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 18)
        v.setSpacing(12)
        head = QHBoxLayout()
        t = label(f"Choose pages from {Path(path).name}", "H2")
        head.addWidget(t)
        head.addStretch(1)
        for text, kind in (("All", "all"), ("None", "none"), ("Odd", "odd"), ("Even", "even")):
            b = button(text)
            b.clicked.connect(lambda _=False, k=kind: self.grid.select_pattern(k))
            head.addWidget(b)
        v.addLayout(head)
        v.addWidget(label("Click pages to include or leave them out. Shift-click to pick a run of pages.", "Muted"))
        self.grid = PageGrid("select")
        self.grid.load(path)
        self.grid.set_checked(chosen)
        self.grid.opened.connect(lambda p: PageViewer(self.grid.doc, p, Path(path).name, self).exec())
        v.addWidget(self.grid, 1)
        foot = QHBoxLayout()
        self.count = label("", "Sub")
        foot.addWidget(self.count)
        foot.addStretch(1)
        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)
        self.ok = button("Use these pages", "PrimarySmall")
        self.ok.clicked.connect(self.accept)
        foot.addWidget(cancel)
        foot.addWidget(self.ok)
        v.addLayout(foot)
        self.grid.changed.connect(self._update)
        self._update()

    def _update(self):
        n = len(self.grid.checked_pages())
        self.count.setText(f"{n} of {self.grid.page_count()} pages selected")
        self.ok.setEnabled(n > 0)

    def pages(self) -> list[int] | None:
        sel = self.grid.checked_pages()
        return None if len(sel) == self.grid.page_count() else sel


def describe_pages(pages: list[int] | None, total: int) -> str:
    """[0,1,2,5] -> 'Pages 1-3, 6 of 9'."""
    if not pages or len(pages) == total:
        return f"All {total} page{'s' if total != 1 else ''}"
    runs, start, prev = [], pages[0], pages[0]
    for p in pages[1:] + [None]:
        if p is not None and p == prev + 1:
            prev = p
            continue
        runs.append(f"{start + 1}" if start == prev else f"{start + 1}-{prev + 1}")
        if p is not None:
            start = prev = p
    return f"Page{'s' if len(pages) > 1 else ''} {', '.join(runs)} of {total}"


def ranges_text(starts: list[int], total: int) -> str:
    """Split points (0-based first pages of new files) -> '1-3, 4-8, 9-12'."""
    bounds = [0] + sorted(s for s in starts if 0 < s < total) + [total]
    out = []
    for a, b in zip(bounds, bounds[1:]):
        out.append(f"{a + 1}" if b - a == 1 else f"{a + 1}-{b}")
    return ", ".join(out)
