"""Generic tool screen: file cards on the left, options and the run button on the right."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QProgressBar, QPushButton, QScrollArea, QSpinBox, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import settings
from ..core import IMAGE_EXT, ocr, pdfops
from . import icons, theme
from .tools import Option, RunContext, Tool
from .widgets import DropZone, FileGrid, Segmented, Toggle, button, label, pick_files
from .worker import Job


class LanguagePicker(QWidget):
    """Tick the languages in the document; download more for free."""

    def __init__(self, selected: list[str], parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.list = QListWidget()
        self.list.setObjectName("Langs")
        self.list.setFixedHeight(96)
        lay.addWidget(self.list)
        row = QHBoxLayout()
        self.add = QComboBox()
        self.add.setAccessibleName("Language to download")
        row.addWidget(self.add, 1)
        self.get = button("Get", tip="Download this language (free, about 1–10 MB)")
        self.get.clicked.connect(self._download)
        row.addWidget(self.get)
        lay.addLayout(row)
        self.status = label("", "Note", wrap=True)
        lay.addWidget(self.status)
        self._selected = set(selected)
        self.reload()

    def reload(self):
        self.list.clear()
        installed = ocr.installed_languages()
        for code in installed:
            it = QListWidgetItem(ocr.LANG_NAMES.get(code, code))
            it.setData(Qt.UserRole, code)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if code in self._selected else Qt.Unchecked)
            self.list.addItem(it)
        self.add.clear()
        for code, name in sorted(ocr.LANG_NAMES.items(), key=lambda x: x[1]):
            if code not in installed:
                self.add.addItem(name, code)

    def value(self) -> list[str]:
        out = [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())
               if self.list.item(i).checkState() == Qt.Checked]
        return out or ["eng"]

    def _download(self):
        code = self.add.currentData()
        if not code:
            return
        self.get.setEnabled(False)
        self.job = Job(lambda progress: ocr.download_language(code, progress))
        self.job.signals.progress.connect(lambda p, m: self.status.setText(f"{m}… {p}%"))
        self.job.signals.done.connect(lambda _: self._downloaded(code))
        self.job.signals.failed.connect(lambda m: (self.status.setText(
            "Download failed. Check your internet connection." + (f" ({m})" if m else "")), self.get.setEnabled(True)))
        self.job.start()

    def _downloaded(self, code):
        self._selected = set(self.value()) | {code}
        self.status.setText(f"{ocr.LANG_NAMES.get(code, code)} is ready to use.")
        self.get.setEnabled(True)
        self.reload()


class OptionField:
    """One option's widget plus its label, with value() and a change signal hookup."""

    def __init__(self, opt: Option, on_change):
        self.opt = opt
        self.box = QWidget()
        lay = QVBoxLayout(self.box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(7)
        k = opt.kind
        if k == "toggle":
            self.w = Toggle(opt.label, bool(opt.default))
            self.w.toggled.connect(on_change)
        else:
            lay.addWidget(label(opt.label, "FieldLabel"))
            if k in ("text", "password"):
                self.w = QLineEdit(str(opt.default or ""))
                self.w.setPlaceholderText(opt.placeholder)
                if k == "password":
                    self.w.setEchoMode(QLineEdit.Password)
                self.w.textChanged.connect(on_change)
            elif k == "int":
                self.w = QSpinBox()
                self.w.setRange(opt.minimum, opt.maximum)
                self.w.setValue(int(opt.default or 0))
                self.w.valueChanged.connect(on_change)
            elif k == "choice" and len(opt.choices) <= 3 and sum(len(c[1]) for c in opt.choices) <= 30:
                self.w = Segmented(opt.choices, str(opt.default))
                self.w.changed.connect(on_change)
            elif k == "choice":
                self.w = QComboBox()
                for v, text in opt.choices:
                    self.w.addItem(text, v)
                self.w.setCurrentIndex(max(0, [c[0] for c in opt.choices].index(str(opt.default))))
                self.w.currentIndexChanged.connect(on_change)
            elif k == "langs":
                self.w = LanguagePicker(list(opt.default or ["eng"]))
            self.w.setAccessibleName(opt.label)
        lay.addWidget(self.w)
        if opt.help:
            lay.addWidget(label(opt.help, "Note", wrap=True))

    def value(self):
        k, w = self.opt.kind, self.w
        if k == "toggle":
            return w.isChecked()
        if k in ("text", "password"):
            return w.text()
        if k == "int":
            return w.value()
        if isinstance(w, Segmented):
            return w.value()
        if isinstance(w, QComboBox):
            return w.currentData()
        if k == "langs":
            return w.value()


class ToolPage(QWidget):
    finished = Signal(object, list, float)   # tool, outputs [(path, note)], seconds

    def __init__(self, tool: Tool, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.tool = tool
        self.job = None
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---------------- left: header + files
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(32, 28, 32, 28)
        lv.setSpacing(16)
        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(4)
        titles.addWidget(label(tool.category, "Eyebrow"))
        titles.addWidget(label(tool.name, "H1"))
        head.addLayout(titles)
        head.addStretch(1)
        self.count = label("", "Muted")
        head.addWidget(self.count)
        head.addSpacing(8)
        self.sort_btn = button("Sort A–Z", icon="sort")
        self.sort_btn.clicked.connect(self._sort)
        self.remove_btn = button("Remove", icon="x")
        self.remove_btn.clicked.connect(lambda: self.grid.remove_selected())
        self.add_btn = button("Add files" if tool.multi else "Choose another file", icon="plus")
        self.add_btn.clicked.connect(self._browse)
        for b in (self.sort_btn, self.remove_btn, self.add_btn):
            head.addWidget(b)
        self.sort_btn.setVisible(tool.multi)
        lv.addLayout(head)
        if tool.hint:
            lv.addWidget(label(tool.hint, "Muted", wrap=True))

        self.stack = QStackedWidget()
        exts = ", ".join(sorted(e.lstrip(".").upper() for e in tool.accepts))[:60]
        self.drop = DropZone("Drop files here, or", f"Accepts {exts}", height=260)
        self.drop.files_dropped.connect(self.add_files)
        self.drop.browse.connect(self._browse)
        self.grid = FileGrid(reorder=tool.ordered or tool.multi)
        self.grid.files_dropped.connect(self.add_files)
        self.grid.changed.connect(self._update)
        self.grid.itemSelectionChanged.connect(self._update)
        self.stack.addWidget(self.drop)
        self.stack.addWidget(self.grid)
        lv.addWidget(self.stack, 1)
        root.addWidget(left, 1)

        # ---------------- right: options
        panel = QWidget()
        panel.setObjectName("Panel")
        panel.setFixedWidth(300)
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(22, 28, 22, 22)
        pv.setSpacing(18)
        pv.addWidget(label("Options", "H2"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        form_host = QWidget()
        form = QVBoxLayout(form_host)
        form.setContentsMargins(0, 0, 4, 0)
        form.setSpacing(16)
        self.fields: list[OptionField] = []
        if tool.single_output:
            self.name_field = QLineEdit(tool.single_output)
            self.name_field.setAccessibleName("File name")
            form.addWidget(label("File name", "FieldLabel"))
            form.addWidget(self.name_field)
        else:
            self.name_field = None
        for opt in tool.options:
            f = OptionField(opt, self._update)
            self.fields.append(f)
            form.addWidget(f.box)
        form.addWidget(label("Save to", "FieldLabel"))
        self.dest = QComboBox()
        self.dest.setAccessibleName("Save to")
        self.dest.addItem("Same folder as the original", "")
        custom = settings.get("output_dir", "")
        if custom:
            self.dest.addItem(custom, custom)
        self.dest.addItem("Choose a folder…", "__choose__")
        self.dest.setCurrentIndex(1 if custom and settings.get("use_output_dir", False) else 0)
        self.dest.activated.connect(self._dest_changed)
        form.addWidget(self.dest)
        form.addStretch(1)
        scroll.setWidget(form_host)
        pv.addWidget(scroll, 1)
        self.footer = label(tool.footer, "Note", wrap=True)
        self.footer.setVisible(bool(tool.footer))
        pv.addWidget(self.footer)
        self.status = label("", "Muted", wrap=True)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.status.hide()
        self.progress.hide()
        pv.addWidget(self.status)
        pv.addWidget(self.progress)
        self.run_btn = QPushButton()
        self.run_btn.setObjectName("Primary")
        self.run_btn.setCursor(Qt.PointingHandCursor)
        self.run_btn.clicked.connect(self._run_or_cancel)
        pv.addWidget(self.run_btn)
        root.addWidget(panel)
        self._update()

    # ---------------------------------------------------------------- files

    def _browse(self):
        self.add_files(pick_files(self, self.tool.accepts, self.tool.multi))

    def add_files(self, files: list[str]):
        ok = [f for f in files if Path(f).suffix.lower() in self.tool.accepts]
        skipped = len(files) - len(ok)
        if not self.tool.multi:
            ok = ok[:1]
            if ok:
                self.grid.clear()
        existing = set(self.grid.files())
        for f in ok:
            if f in existing:
                continue
            ext = Path(f).suffix.lower()
            size = settings.file_size(f)
            if ext == ".pdf":
                n = pdfops.page_count(f)
                meta = f"{n} page{'s' if n != 1 else ''} · {size}" if n else f"Locked or damaged · {size}"
            elif ext in IMAGE_EXT:
                meta = f"Image · {size}"
            else:
                meta = f"{ext.lstrip('.').upper()} · {size}"
            self.grid.add_file(f, meta)
        if skipped:
            self.status.setText(f"{skipped} file(s) skipped: this tool doesn’t accept that type.")
            self.status.show()
        self._update()

    def _sort(self):
        self.grid.sortItems()
        self._update()

    def _dest_changed(self, i):
        if self.dest.itemData(i) == "__choose__":
            d = QFileDialog.getExistingDirectory(self, "Save files to")
            if d:
                settings.put("output_dir", d)
                if self.dest.count() == 3:
                    self.dest.removeItem(1)
                self.dest.insertItem(1, d, d)
                self.dest.setCurrentIndex(1)
            else:
                self.dest.setCurrentIndex(0)
        settings.put("use_output_dir", self.dest.currentIndex() == 1)

    # ---------------------------------------------------------------- state

    def _update(self, *_):
        files = self.grid.files()
        self.stack.setCurrentIndex(1 if files else 0)
        pages = sum(pdfops.page_count(f) for f in files if f.lower().endswith(".pdf")) if len(files) < 60 else 0
        txt = f"{len(files)} file{'s' if len(files) != 1 else ''}" if files else ""
        if pages:
            txt += f" · {pages} pages"
        self.count.setText(txt)
        self.remove_btn.setVisible(bool(files))
        self.remove_btn.setEnabled(bool(self.grid.selectedItems()))
        self.add_btn.setVisible(bool(files))
        self.sort_btn.setVisible(self.tool.ordered and len(files) > 1)
        values = self.values()
        for f in self.fields:
            if f.opt.visible_if:
                k, v = f.opt.visible_if
                f.box.setVisible(str(values.get(k)) == v)
        if not self.job:
            n = len(files)
            label_ = self.tool.button.format(n=n)
            self.run_btn.setText(label_)
            need = 2 if self.tool.key == "merge" else 1
            self.run_btn.setEnabled(n >= need)

    def values(self) -> dict:
        return {f.opt.key: f.value() for f in self.fields}

    def _out_dir_for(self, src: str) -> str:
        d = self.dest.currentData()
        if d and d != "__choose__":
            return d
        return str(Path(src).parent)

    # ---------------------------------------------------------------- run

    def _run_or_cancel(self):
        if self.job:
            self.job.cancelled = True
            self.status.setText("Stopping…")
            return
        files = self.grid.files()
        if not files:
            return
        name = ""
        if self.name_field is not None:
            name = self.name_field.text().strip() or self.tool.single_output
            if not name.lower().endswith(".pdf"):
                name += ".pdf"
        ctx = RunContext(self._out_dir_for, name)
        opts = self.values()
        tool = self.tool
        started = time.time()
        self.job = Job(lambda progress: tool.run(files, opts, ctx, progress))
        self.job.signals.progress.connect(self._on_progress)
        self.job.signals.done.connect(lambda outs: self._on_done(outs, time.time() - started))
        self.job.signals.failed.connect(self._on_failed)
        self.progress.setValue(0)
        self.progress.show()
        self.status.setText("Starting…")
        self.status.show()
        self.run_btn.setText("Cancel")
        self.run_btn.setObjectName("")
        self.run_btn.style().unpolish(self.run_btn)
        self.run_btn.style().polish(self.run_btn)
        self.job.start()

    def _reset_button(self):
        self.job = None
        self.run_btn.setObjectName("Primary")
        self.run_btn.style().unpolish(self.run_btn)
        self.run_btn.style().polish(self.run_btn)
        self.progress.hide()
        self._update()

    def _on_progress(self, pct, msg):
        self.progress.setValue(pct)
        if msg:
            self.status.setText(msg)

    def _on_done(self, outs, seconds):
        self._reset_button()
        self.status.hide()
        outs = [o if isinstance(o, tuple) else (o, "") for o in outs]
        settings.add_recent([p for p, _ in outs], self.tool.key)
        self.finished.emit(self.tool, outs, seconds)

    def _on_failed(self, msg):
        self._reset_button()
        if not msg:
            self.status.setText("Stopped.")
            return
        self.status.setText("")
        self.status.hide()
        QMessageBox.warning(self, self.tool.name, msg)

    def clear(self):
        self.grid.clear()
        self._update()


class ResultPage(QWidget):
    back_to_tool = Signal(str)
    home = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(40, 76, 40, 28)
        col = QWidget()
        col.setMaximumWidth(760)
        self.lay = QVBoxLayout(col)
        self.lay.setSpacing(14)
        outer.addWidget(col, 0, Qt.AlignHCenter | Qt.AlignTop)
        outer.addStretch(1)
        badge = label()
        badge.setPixmap(icons.pixmap("check", theme.SUCCESS, 30, 2.2))
        badge.setFixedSize(56, 56)
        badge.setAlignment(Qt.AlignCenter)
        badge.setStyleSheet("background: rgba(63,185,122,0.14); border-radius: 28px;")
        self.lay.addWidget(badge, 0, Qt.AlignHCenter)
        self.title = label("", "H1")
        self.title.setStyleSheet("font-size: 24px; font-weight: 600;")
        self.title.setAlignment(Qt.AlignCenter)
        self.sub = label("", "Sub")
        self.sub.setAlignment(Qt.AlignCenter)
        self.lay.addWidget(self.title)
        self.lay.addWidget(self.sub)
        btns = QHBoxLayout()
        btns.setAlignment(Qt.AlignCenter)
        self.open_folder = button("Open folder", "PrimarySmall", "folder", "white")
        self.open_folder.setMinimumHeight(40)
        self.again = button("Do another")
        self.again.setMinimumHeight(40)
        self.all_tools = button("All tools")
        self.all_tools.setMinimumHeight(40)
        for b in (self.open_folder, self.again, self.all_tools):
            btns.addWidget(b)
        self.lay.addLayout(btns)
        self.lay.addSpacing(14)
        self.list_box = QWidget()
        self.list_box.setObjectName("Box")
        self.list_box.setStyleSheet(f"#Box {{ background: {theme.SURFACE}; border: 1px solid {theme.BORDER}; border-radius: 12px; }}")
        self.rows = QVBoxLayout(self.list_box)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.list_box)
        scroll.setMaximumHeight(360)
        self.lay.addWidget(scroll)
        self.footer = label("", "Note", wrap=True)
        self.footer.setAlignment(Qt.AlignCenter)
        self.lay.addWidget(self.footer)
        self.again.clicked.connect(lambda: self.back_to_tool.emit(self.tool.key))
        self.all_tools.clicked.connect(self.home.emit)
        self.tool = None

    def show_result(self, tool: Tool, outs: list[tuple[str, str]], seconds: float):
        from .widgets import open_path, show_in_folder
        self.tool = tool
        n = len(outs)
        noun = f"{n} file{'s' if n != 1 else ''}"
        self.title.setText(tool.done_title.format(n=noun))
        folder = str(Path(outs[0][0]).parent) if outs else ""
        self.sub.setText(f"Saved to {folder} · took {seconds:.0f} second{'s' if round(seconds) != 1 else ''}")
        self.footer.setText(tool.footer if tool.key in ("pdf2word", "ocr") else "")
        try:
            self.open_folder.clicked.disconnect()
        except (RuntimeError, TypeError):
            pass
        self.open_folder.clicked.connect(lambda: show_in_folder(outs[0][0]) if outs else None)
        while self.rows.count():
            w = self.rows.takeAt(0).widget()
            if w:
                w.setParent(None)
        for i, (path, note) in enumerate(outs):
            p = Path(path)
            row = QWidget()
            row.setFixedHeight(64)
            if i:
                row.setStyleSheet(f"border-top: 1px solid {theme.BORDER};")
            h = QHBoxLayout(row)
            h.setContentsMargins(18, 0, 14, 0)
            h.setSpacing(14)
            tag = label((p.suffix.lstrip(".") or "DIR").upper()[:4])
            tag.setFixedSize(38, 42)
            tag.setAlignment(Qt.AlignHCenter | Qt.AlignBottom)
            color = {"DOCX": "#8DB4FF", "PDF": theme.ACCENT_TEXT}.get(tag.text(), theme.TEXT_SOFT)
            tag.setStyleSheet(f"background: {theme.RAISED}; border: 0; border-radius: 5px; color: {color}; "
                              "font-size: 10px; font-weight: 700; padding-bottom: 5px;")
            h.addWidget(tag)
            col = QVBoxLayout()
            col.setSpacing(2)
            nm = label(p.name)
            nm.setStyleSheet("border: 0; font-weight: 600;")
            meta = label(" · ".join(x for x in (settings.file_size(path) if p.is_file() else "folder", note) if x), "Muted")
            meta.setStyleSheet("border: 0;")
            col.addWidget(nm)
            col.addWidget(meta)
            h.addLayout(col, 1)
            ob = button("Open")
            ob.setStyleSheet("")
            ob.clicked.connect(lambda _=False, x=path: open_path(x))
            fb = button("", "Ghost", "folder", theme.SUB, tip="Show in folder")
            fb.clicked.connect(lambda _=False, x=path: show_in_folder(x))
            h.addWidget(ob)
            h.addWidget(fb)
            self.rows.addWidget(row)
        if settings.get("open_when_done", False) and outs:
            open_path(outs[0][0])
