"""Add or remove a watermark, with a live preview of the real page."""
from __future__ import annotations

import time
from pathlib import Path

import pymupdf
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (QButtonGroup, QFileDialog, QGridLayout, QHBoxLayout, QLineEdit, QMessageBox,
                               QPushButton, QSizePolicy, QSlider, QStackedWidget, QVBoxLayout, QWidget)

from .. import settings
from ..core import watermark
from ..core.pdfops import PdfError, open_pdf, parse_pages, save
from . import theme
from .tools import BY_KEY
from .widgets import DropZone, ElidedLabel, Segmented, Toggle, button, icon_tile, label, pick_files
from .worker import Job

COLORS = ["#D13B34", "#6B7280", "#2F6FDB", "#1B1F27"]
GRID = ["top-left", "top-center", "top-right", "middle-left", "center", "middle-right",
        "bottom-left", "bottom-center", "bottom-right"]


class PreviewView(QWidget):
    """Paints the rendered page scaled to fit whatever space it gets. While adding a watermark, a press or
    drag on the page moves the watermark there (reported as fractions of the page)."""
    moved = Signal(float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.img = QImage()
        self.draggable = False
        self.marker = None          # (fx, fy) of the watermark centre, drawn as a crosshair while dragging
        self._dragging = False
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(200, 200)

    def set_image(self, img: QImage):
        self.img = img
        self.update()

    def paintEvent(self, _):
        if self.img.isNull():
            return
        from PySide6.QtGui import QPainter
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        s = min(self.width() / self.img.width(), self.height() / self.img.height())
        w, h = self.img.width() * s, self.img.height() * s
        from PySide6.QtCore import QRectF
        r = QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)
        p.drawImage(r, self.img)
        if self._dragging and self.marker is not None:
            from PySide6.QtGui import QColor, QPen
            x, y = r.x() + r.width() * self.marker[0], r.y() + r.height() * self.marker[1]
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor(theme.ACCENT), 1.5, Qt.DashLine))
            p.drawLine(int(r.left()), int(y), int(r.right()), int(y))
            p.drawLine(int(x), int(r.top()), int(x), int(r.bottom()))
            p.setBrush(QColor(theme.ACCENT))
            p.drawEllipse(QRectF(x - 5, y - 5, 10, 10))

    def _page_rect(self):
        from PySide6.QtCore import QRectF
        if self.img.isNull():
            return None
        s = min(self.width() / self.img.width(), self.height() / self.img.height())
        w, h = self.img.width() * s, self.img.height() * s
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def _report(self, pos):
        r = self._page_rect()
        if r is None or r.width() < 1:
            return
        fx = min(1.0, max(0.0, (pos.x() - r.x()) / r.width()))
        fy = min(1.0, max(0.0, (pos.y() - r.y()) / r.height()))
        self.marker = (fx, fy)
        self.update()
        self.moved.emit(fx, fy)

    def mousePressEvent(self, e):
        if self.draggable and e.button() == Qt.LeftButton and self._page_rect() is not None \
                and self._page_rect().contains(e.position()):
            self._dragging = True
            self._report(e.position())

    def mouseMoveEvent(self, e):
        if self._dragging:
            self._report(e.position())
        elif self.draggable:
            r = self._page_rect()
            self.setCursor(Qt.SizeAllCursor if r is not None and r.contains(e.position()) else Qt.ArrowCursor)

    def mouseReleaseEvent(self, e):
        if self._dragging:
            self._dragging = False
            self.update()


def _slider(lo, hi, val):
    s = QSlider(Qt.Horizontal)
    s.setRange(lo, hi)
    s.setValue(val)
    return s


class WatermarkPage(QWidget):
    finished = Signal(object, list, float)
    back = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.path = None
        self.doc = None
        self.page_no = 0
        self.image_path = None
        self.color = COLORS[0]
        self.position = "center"
        self.job = None
        self._timer = QTimer(self, singleShot=True, interval=180, timeout=self._render)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(32, 18, 32, 24)
        lv.setSpacing(16)
        back = button("All tools", "Back", "back", theme.SUB)
        back.clicked.connect(self.back.emit)
        lv.addWidget(back, 0, Qt.AlignLeft)
        head = QHBoxLayout()
        head.setSpacing(14)
        head.addWidget(icon_tile("drop", size=48, icon_size=24), 0, Qt.AlignTop)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(label("Watermark", "H1"))
        self.title = ElidedLabel("Add a text or logo watermark, or remove one", "Sub")
        titles.addWidget(self.title)
        head.addLayout(titles, 1)
        self.choose = button("Change file", "Small", icon="file")
        self.choose.clicked.connect(self._browse)
        self.choose.hide()
        head.addWidget(self.choose)
        self.mode = Segmented([("add", "Add watermark"), ("remove", "Remove watermark")])
        self.mode.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.mode.changed.connect(self._mode_changed)
        head.addWidget(self.mode)
        lv.addLayout(head)

        self.left_stack = QStackedWidget()
        drop = DropZone("Drop a PDF here, or", "One file at a time", height=260)
        drop.files_dropped.connect(lambda f: self.load(f[0]))
        drop.browse.connect(self._browse)
        self.left_stack.addWidget(drop)
        canvas = QWidget()
        canvas.setObjectName("Canvas")
        canvas.setStyleSheet(f"#Canvas {{ background: {theme.CANVAS}; border: 1px solid {theme.BORDER}; border-radius: 12px; }}")
        cv = QVBoxLayout(canvas)
        cv.setContentsMargins(16, 16, 16, 12)
        row = QHBoxLayout()
        self.prev = button("", icon="back", tip="Previous page")
        self.next = button("", icon="next", tip="Next page")
        self.prev.clicked.connect(lambda: self._go(-1))
        self.next.clicked.connect(lambda: self._go(1))
        self.preview = PreviewView()
        self.preview.setMouseTracking(True)
        self.preview.draggable = True
        self.preview.setToolTip("Drag on the page to move the watermark")
        self.preview.moved.connect(self._dragged_to)
        row.addWidget(self.prev)
        row.addWidget(self.preview, 1)
        row.addWidget(self.next)
        cv.addLayout(row, 1)
        self.page_label = label("", "Muted")
        self.page_label.setAlignment(Qt.AlignCenter)
        cv.addWidget(self.page_label)
        self.left_stack.addWidget(canvas)
        lv.addWidget(self.left_stack, 1)
        root.addWidget(left, 1)

        panel = QWidget()
        panel.setObjectName("Panel")
        panel.setFixedWidth(300)
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(22, 28, 22, 22)
        pv.setSpacing(18)
        self.opt_stack = QStackedWidget()
        self.opt_stack.addWidget(self._add_panel())
        self.opt_stack.addWidget(self._remove_panel())
        pv.addWidget(self.opt_stack, 1)
        self.status = label("", "Muted", wrap=True)
        pv.addWidget(self.status)
        self.apply_btn = QPushButton("Apply watermark")
        self.apply_btn.setObjectName("Primary")
        self.apply_btn.setCursor(Qt.PointingHandCursor)
        self.apply_btn.clicked.connect(self._apply)
        self.apply_btn.setEnabled(False)
        pv.addWidget(self.apply_btn)
        root.addWidget(panel)

    # ---------------------------------------------------------------- panels

    def _add_panel(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(16)
        self.kind = Segmented([("text", "Text"), ("image", "Image or logo")])
        self.kind.changed.connect(self._kind_changed)
        v.addWidget(self.kind)
        self.text_box = QWidget()
        tv = QVBoxLayout(self.text_box)
        tv.setContentsMargins(0, 0, 0, 0)
        tv.setSpacing(7)
        tv.addWidget(label("Text", "FieldLabel"))
        self.text = QLineEdit("CONFIDENTIAL")
        self.text.setAccessibleName("Watermark text")
        self.text.textChanged.connect(self._changed)
        tv.addWidget(self.text)
        v.addWidget(self.text_box)
        self.image_box = QWidget()
        iv = QVBoxLayout(self.image_box)
        iv.setContentsMargins(0, 0, 0, 0)
        iv.setSpacing(7)
        iv.addWidget(label("Image", "FieldLabel"))
        self.image_btn = button("Choose image…", icon="image")
        self.image_btn.clicked.connect(self._choose_image)
        iv.addWidget(self.image_btn)
        self.image_box.hide()
        v.addWidget(self.image_box)

        self.size_label, self.size = label("", "FieldLabel"), _slider(10, 140, 48)
        self.opacity_label, self.opacity = label("", "FieldLabel"), _slider(5, 100, 25)
        self.angle_label, self.angle = label("", "FieldLabel"), _slider(-90, 90, -40)
        for lb, s in ((self.size_label, self.size), (self.opacity_label, self.opacity), (self.angle_label, self.angle)):
            s.valueChanged.connect(self._changed)
            s.setAccessibleName(lb.text())
            box = QVBoxLayout()
            box.setSpacing(8)
            box.addWidget(lb)
            box.addWidget(s)
            v.addLayout(box)

        row = QHBoxLayout()
        row.setSpacing(18)
        pos_col = QVBoxLayout()
        pos_col.addWidget(label("Position", "FieldLabel"))
        grid = QGridLayout()
        grid.setSpacing(4)
        self.pos_group = QButtonGroup(self)
        for i, name in enumerate(GRID):
            b = QPushButton()
            b.setCheckable(True)
            b.setFixedSize(26, 24)
            b.setToolTip(name.replace("-", " ").capitalize())
            b.setAccessibleName(b.toolTip())
            b.setStyleSheet(f"QPushButton {{ background: {theme.SELECTED}; border: 0; border-radius: 4px; min-height: 0; padding: 0; }}"
                            f"QPushButton:checked {{ background: {theme.ACCENT}; }}")
            b.setChecked(name == self.position)
            b.clicked.connect(lambda _=False, n=name: self._set_pos(n))
            self.pos_group.addButton(b)
            grid.addWidget(b, i // 3, i % 3)
        pos_col.addLayout(grid)
        row.addLayout(pos_col)
        self.color_col = QVBoxLayout()
        self.color_col.addWidget(label("Colour", "FieldLabel"))
        sw = QHBoxLayout()
        sw.setSpacing(8)
        self.color_group = QButtonGroup(self)
        for c in COLORS:
            b = QPushButton()
            b.setCheckable(True)
            b.setFixedSize(24, 24)
            b.setToolTip(c)
            b.setAccessibleName(f"Colour {c}")
            b.setStyleSheet(f"QPushButton {{ background: {c}; border: 1px solid rgba(16,24,40,0.18); border-radius: 12px; min-height: 0; padding: 0; }}"
                            f"QPushButton:checked {{ border: 2px solid {theme.TEXT}; }}")
            b.setChecked(c == self.color)
            b.clicked.connect(lambda _=False, c=c: self._set_color(c))
            self.color_group.addButton(b)
            sw.addWidget(b)
        sw.addStretch(1)
        self.color_col.addLayout(sw)
        self.color_col.addStretch(1)
        row.addLayout(self.color_col, 1)
        v.addLayout(row)

        v.addWidget(label("Apply to pages", "FieldLabel"))
        self.pages = QLineEdit("all")
        self.pages.setPlaceholderText("all, or e.g. 1-3, 5")
        self.pages.setAccessibleName("Apply to pages")
        v.addWidget(self.pages)
        v.addStretch(1)
        self._labels()
        return w

    def _remove_panel(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(14)
        v.addWidget(label("Remove", "H2"))
        v.addWidget(label("Watermarks marked as watermarks (by this app, Adobe Acrobat and most PDF tools) and "
                          "watermark layers are always removed.", "Note", wrap=True))
        self.rm_annots = Toggle("Watermark annotations", True)
        self.rm_stamps = Toggle("Stamps (e.g. “Approved”)", False)
        for t in (self.rm_annots, self.rm_stamps):
            t.toggled.connect(self._changed)
            v.addWidget(t)
        v.addWidget(label("Also remove this text", "FieldLabel"))
        self.rm_text = QLineEdit()
        self.rm_text.setPlaceholderText("e.g. DRAFT")
        self.rm_text.setAccessibleName("Also remove this text")
        self.rm_text.textChanged.connect(self._changed)
        v.addWidget(self.rm_text)
        v.addWidget(label("Removing text also removes anything that overlaps it exactly. Watermarks that are part of "
                          "a scanned image can’t be removed.", "Note", wrap=True))
        v.addStretch(1)
        return w

    def _labels(self):
        self.size_label.setText(f"Size  ·  {self.size.value()}{' pt' if self.kind.value() == 'text' else '%'}")
        self.opacity_label.setText(f"Opacity  ·  {self.opacity.value()}%")
        self.angle_label.setText(f"Rotation  ·  {self.angle.value()}°")

    # ---------------------------------------------------------------- state

    def set_mode(self, mode: str):
        self.mode.set_value(mode)
        self._mode_changed(mode)

    def _mode_changed(self, mode):
        self.opt_stack.setCurrentIndex(0 if mode == "add" else 1)
        self.preview.draggable = mode == "add"
        self.apply_btn.setText("Apply watermark" if mode == "add" else "Remove watermarks")
        self._changed()

    def _kind_changed(self, kind):
        self.text_box.setVisible(kind == "text")
        self.image_box.setVisible(kind == "image")
        for i in range(self.color_col.count()):
            item = self.color_col.itemAt(i)
            if item.widget():
                item.widget().setVisible(kind == "text")
            elif item.layout():
                for j in range(item.layout().count()):
                    if item.layout().itemAt(j).widget():
                        item.layout().itemAt(j).widget().setVisible(kind == "text")
        if kind == "image" and self.size.value() > 100:
            self.size.setValue(40)
        self._changed()

    def _set_pos(self, name):
        self.position = name
        self.pos_group.setExclusive(True)
        self._changed()

    def _dragged_to(self, fx, fy):
        """The watermark was dragged in the preview: any spot, not just the nine presets."""
        self.position = (round(fx, 4), round(fy, 4))
        self.pos_group.setExclusive(False)
        for b in self.pos_group.buttons():
            b.setChecked(False)
        self._timer.setInterval(60)
        self._changed()

    def _set_color(self, c):
        self.color = c
        self._changed()

    def _choose_image(self):
        f, _ = QFileDialog.getOpenFileName(self, "Choose an image", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp)")
        if f:
            self.image_path = f
            self.image_btn.setText(Path(f).name)
            self._changed()

    def _browse(self):
        files = pick_files(self, {".pdf"}, multi=False)
        if files:
            self.load(files[0])

    def load(self, path: str):
        try:
            self.doc = open_pdf(path)
        except PdfError as e:
            QMessageBox.warning(self, "Watermark", str(e))
            return
        self.path = path
        self.page_no = 0
        self.title.setText(Path(path).name)
        self.choose.show()
        self.left_stack.setCurrentIndex(1)
        self.apply_btn.setEnabled(True)
        self._changed()

    def _go(self, step):
        if self.doc:
            self.page_no = max(0, min(self.doc.page_count - 1, self.page_no + step))
            self._render()

    def _changed(self, *_):
        self._labels()
        if self.doc:
            self._timer.start()

    def _settings(self):
        return dict(
            text=self.text.text(), size=self.size.value(), opacity=self.opacity.value() / 100,
            angle=self.angle.value(), color=self.color, position=self.position,
        )

    def _apply_to(self, doc, pages=None, progress=None):
        if self.mode.value() == "add":
            s = self._settings()
            if self.kind.value() == "image":
                if not self.image_path:
                    raise PdfError("Choose an image first.")
                watermark.apply_image(doc, self.image_path, s["size"] / 100, s["opacity"], s["angle"],
                                      s["position"], pages)
            else:
                watermark.apply_text(doc, s["text"], s["size"], s["opacity"], s["angle"], s["color"],
                                     s["position"], pages)
            return None
        return watermark.remove(doc, self.rm_text.text(), self.rm_annots.isChecked(), self.rm_stamps.isChecked(),
                                progress)

    def _render(self):
        if not self.doc:
            return
        tmp = pymupdf.open()
        tmp.insert_pdf(self.doc, from_page=self.page_no, to_page=self.page_no)
        try:
            self._apply_to(tmp, [0] if self.mode.value() == "add" else None)
            self.status.setText("")
        except PdfError as e:
            self.status.setText(str(e))
        except Exception as e:  # noqa: BLE001
            self.status.setText(f"Preview failed: {e}")
        page = tmp[0]
        zoom = 1600 / max(page.rect.width, page.rect.height)  # sharp enough for any window size
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        self.preview.set_image(QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy())
        self.page_label.setText(f"Page {self.page_no + 1} of {self.doc.page_count}"
                                + ("  ·  preview of the result" if self.mode.value() == "remove" else ""))
        self.prev.setEnabled(self.page_no > 0)
        self.next.setEnabled(self.page_no < self.doc.page_count - 1)

    def showEvent(self, e):
        super().showEvent(e)
        if self.doc:
            self._timer.start()

    # ---------------------------------------------------------------- apply

    def _apply(self):
        if not self.doc or self.job:
            return
        adding = self.mode.value() == "add"
        pages = None
        try:
            if adding:
                pages = sorted({p for g in parse_pages(self.pages.text(), self.doc.page_count) for p in g})
        except PdfError as e:
            QMessageBox.warning(self, "Watermark", str(e))
            return
        src = self.path
        out_dir = settings.get("output_dir", "") if settings.get("use_output_dir", False) else ""
        out = str(Path(out_dir or Path(src).parent) / f"{Path(src).stem}_{'watermarked' if adding else 'clean'}.pdf")
        started = time.time()

        def work(progress):
            doc = open_pdf(src)
            counts = self._apply_to(doc, pages, progress)
            path = save(doc, out)
            if adding:
                return [(path, f"Watermark on {len(pages)} page{'s' if len(pages) != 1 else ''}")]
            total = sum(counts.values())
            note = f"{total} item{'s' if total != 1 else ''} removed" if total else "No removable watermark found"
            return [(path, note)]

        self.apply_btn.setEnabled(False)
        self.status.setText("Working…")
        self.job = Job(work, "Adding watermark" if adding else "Removing watermark", cancellable=not adding)
        self.job.signals.progress.connect(lambda p, m: self.status.setText(f"{m} · {p}%"))
        self.job.signals.done.connect(lambda outs: self._done(outs, time.time() - started, adding))
        self.job.signals.failed.connect(self._failed)
        self.job.start()

    def _done(self, outs, seconds, adding):
        self.job = None
        self.apply_btn.setEnabled(True)
        self.status.setText("")
        key = "wm_add" if adding else "wm_remove"
        settings.add_recent([p for p, _ in outs], key)
        tool = BY_KEY[key]
        tool.done_title = "Watermark added" if adding else "Watermark removed"
        self.finished.emit(tool, outs, seconds)

    def _failed(self, msg):
        self.job = None
        self.apply_btn.setEnabled(True)
        self.status.setText("")
        if msg:
            QMessageBox.warning(self, "Watermark", msg)
