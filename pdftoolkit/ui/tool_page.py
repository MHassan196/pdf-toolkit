"""Generic tool screen: a live preview of the file's pages on the left, options and the run button on the right."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QProgressBar, QPushButton, QScrollArea, QSpinBox, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import settings
from ..core import IMAGE_EXT, ocr, pdfops
from . import icons, theme
from .pages import PageGrid, PagePicker, PageViewer, describe_pages, ranges_text
from .tools import Option, RunContext, Tool
from .widgets import (ChoiceList, DropZone, ElidedLabel, FileGrid, Segmented, Toggle, button, icon_tile, label,
                      pick_files, render_thumb)
from .worker import Job
from ..core.docx_render import WORD_PREVIEW_EXT, preview_doc


class LanguagePicker(QWidget):
    """Tick the languages in the document; download more for free."""

    def __init__(self, selected: list[str], parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.list = QListWidget()
        self.list.setObjectName("Langs")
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
        self.list.setFixedHeight(min(5, max(1, self.list.count())) * 32 + 6)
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
        self.job = Job(lambda progress: ocr.download_language(code, progress),
                       f"Downloading {ocr.LANG_NAMES.get(code, code)}")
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
            elif k == "choice" and len(opt.choices[0]) == 3:
                self.w = ChoiceList(opt.choices, str(opt.default))
                self.w.changed.connect(on_change)
            elif k == "choice" and len(opt.choices) <= 3 and sum(len(c[1]) for c in opt.choices) <= 30:
                self.w = Segmented(opt.choices, str(opt.default))
                self.w.changed.connect(on_change)
            elif k == "choice":
                self.w = QComboBox()
                for c in opt.choices:
                    self.w.addItem(c[1], c[0])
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
        if isinstance(w, (Segmented, ChoiceList)):
            return w.value()
        if isinstance(w, QComboBox):
            return w.currentData()
        if k == "langs":
            return w.value()


def file_meta(f: str) -> str:
    ext = Path(f).suffix.lower()
    size = settings.file_size(f)
    if ext == ".pdf":
        n = pdfops.page_count(f)
        return f"{n} page{'s' if n != 1 else ''} · {size}" if n else f"Password protected · {size}"
    if ext in IMAGE_EXT:
        return f"Image · {size}"
    return f"{ext.lstrip('.').upper()} document · {size}"


class ToolPage(QWidget):
    finished = Signal(object, list, float)   # tool, outputs [(path, note)], seconds
    back = Signal()

    def __init__(self, tool: Tool, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.tool = tool
        self.job = None
        self.files: list[str] = []
        self.current = ""                       # file shown in the page preview
        self.page_sel: dict[str, list[int] | None] = {}
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---------------- left: header + workspace
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(32, 18, 32, 24)
        lv.setSpacing(16)
        back = button("All tools", "Back", "back", theme.SUB)
        back.clicked.connect(self.back.emit)
        lv.addWidget(back, 0, Qt.AlignLeft)
        head = QHBoxLayout()
        head.setSpacing(14)
        head.addWidget(icon_tile(tool.icon, size=48, icon_size=24), 0, Qt.AlignTop)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(label(tool.name, "H1"))
        titles.addWidget(label(tool.hint or tool.desc, "Sub", wrap=True))
        head.addLayout(titles, 1)
        lv.addLayout(head)

        self.stack = QStackedWidget()
        exts = ", ".join(sorted(e.lstrip(".").upper() for e in tool.accepts))
        what = "files" if tool.multi else "a file"
        self.drop = DropZone(f"Drop {what} here, or", f"Accepts {exts}", height=260)
        self.drop.files_dropped.connect(self.add_files)
        self.drop.browse.connect(self._browse)
        self.stack.addWidget(self.drop)
        self.stack.addWidget(self._workspace())
        lv.addWidget(self.stack, 1)
        root.addWidget(left, 1)
        root.addWidget(self._panel())
        self._update()

    # ---------------------------------------------------------------- building
    def _workspace(self) -> QWidget:
        tool = self.tool
        ws = QWidget()
        v = QVBoxLayout(ws)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)

        # file bar: what is loaded + file actions
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.file_title = ElidedLabel("")
        self.file_title.setStyleSheet("font-weight: 600; font-size: 14px;")
        self.file_sub = label("", "Muted")
        col = QVBoxLayout()
        col.setSpacing(1)
        col.addWidget(self.file_title)
        col.addWidget(self.file_sub)
        bar.addLayout(col, 1)
        self.pick_btn = button("Choose pages", icon="pages", tip="Pick which pages of this file to use")
        self.pick_btn.clicked.connect(self._pick_pages)
        self.sort_btn = button("Sort A–Z", icon="sort")
        self.sort_btn.clicked.connect(self._sort)
        self.remove_btn = button("Remove", icon="x", tip="Remove the selected file")
        self.remove_btn.clicked.connect(self._remove_current)
        self.add_btn = button("Add files" if tool.multi else "Change file", icon="plus" if tool.multi else "file")
        self.add_btn.clicked.connect(self._browse)
        for b in (self.pick_btn, self.sort_btn, self.remove_btn, self.add_btn):
            b.setObjectName("Small")
            bar.addWidget(b)
        v.addLayout(bar)

        body = QHBoxLayout()
        body.setSpacing(12)
        # list of files (only when several files are loaded and the preview shows one at a time)
        self.file_list = QListWidget()
        self.file_list.setObjectName("FileList")
        self.file_list.setFixedWidth(230)
        self.file_list.setIconSize(QSize(34, 44))
        self.file_list.setSpacing(2)
        self.file_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.file_list.setTextElideMode(Qt.ElideMiddle)
        self.file_list.currentRowChanged.connect(self._file_chosen)
        self.file_list.setStyleSheet(
            f"QListWidget#FileList::item {{ padding: 6px; border-radius: 8px; color: {theme.TEXT_SOFT}; }}"
            f"QListWidget#FileList::item:selected {{ background: {theme.SELECTED}; color: {theme.TEXT}; }}"
            f"QListWidget#FileList::item:hover {{ background: {theme.RAISED}; }}")
        body.addWidget(self.file_list)

        right = QVBoxLayout()
        right.setSpacing(8)
        # tool strip above the preview
        strip = QHBoxLayout()
        strip.setSpacing(6)
        self.strip_info = ElidedLabel("", "Sub")
        strip.addWidget(self.strip_info, 1)
        self.strip_buttons: list[QPushButton] = []
        mode = tool.pages
        if tool.cards:
            pass
        elif mode == "select":
            for text, kind in (("All", "all"), ("None", "none"), ("Odd", "odd"), ("Even", "even")):
                b = button(text, "Small")
                b.clicked.connect(lambda _=False, k=kind: self.grid.select_pattern(k))
                strip.addWidget(b)
        elif mode == "organize":
            for text, ic, fn, tip in (
                    ("", "rotate-left", lambda: self.grid.rotate(270), "Rotate left (selected pages, or all)"),
                    ("", "rotate", lambda: self.grid.rotate(90), "Rotate right (selected pages, or all)"),
                    ("Remove", "trash", lambda: self.grid.toggle_delete(), "Remove or restore the selected pages (Delete)"),
                    ("Reverse", "reverse", lambda: self.grid.reverse(), "Reverse the page order"),
                    ("Reset", "undo", lambda: self.grid.reset(), "Undo all changes")):
                b = button(text, "Small", icon=ic, tip=tip)
                b.clicked.connect(fn)
                strip.addWidget(b)
        right.addLayout(strip)

        self.preview = QStackedWidget()
        if tool.cards:
            self.cards = FileGrid(reorder=True)
            self.cards.files_dropped.connect(self.add_files)
            self.cards.changed.connect(self._cards_changed)
            self.cards.itemSelectionChanged.connect(self._update)
            self.cards.itemDoubleClicked.connect(lambda it: self._pick_pages())
            self.preview.addWidget(self.cards)
            self.grid = None
        else:
            self.cards = None
            self.grid = PageGrid("select" if mode == "select" else mode if mode in ("split", "organize") else "view")
            self.grid.changed.connect(self._grid_changed)
            self.grid.opened.connect(self._open_page)
            self.preview.addWidget(self.grid)
        self.no_preview = label("", "Muted", wrap=True)
        self.no_preview.setAlignment(Qt.AlignCenter)
        self.no_preview.setStyleSheet(f"background: {theme.CANVAS}; border: 1px solid {theme.BORDER}; "
                                      "border-radius: 12px; padding: 30px;")
        self.preview.addWidget(self.no_preview)
        right.addWidget(self.preview, 1)
        body.addLayout(right, 1)
        v.addLayout(body, 1)
        return ws

    def _panel(self) -> QWidget:
        tool = self.tool
        panel = QWidget()
        panel.setObjectName("Panel")
        panel.setFixedWidth(330)
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(22, 24, 22, 22)
        pv.setSpacing(14)
        pv.addWidget(label("Options" if tool.options else "Output", "H2"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        form_host = QWidget()
        form = QVBoxLayout(form_host)
        form.setContentsMargins(0, 0, 6, 0)
        form.setSpacing(16)
        self.fields: list[OptionField] = []
        self.field_by_key: dict[str, OptionField] = {}
        if tool.single_output:
            self.name_field = QLineEdit(tool.single_output)
            self.name_field.setAccessibleName("File name")
            form.addWidget(label("File name", "FieldLabel"))
            form.addWidget(self.name_field)
        else:
            self.name_field = None
        for opt in tool.options:
            f = OptionField(opt, self._options_changed)
            self.fields.append(f)
            self.field_by_key[opt.key] = f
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
        self.summary = label("", "Sub", wrap=True)
        pv.addWidget(self.summary)
        self.error = label("", "Error", wrap=True)
        self.error.hide()
        pv.addWidget(self.error)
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
        return panel

    # ---------------------------------------------------------------- files
    def _browse(self):
        self.add_files(pick_files(self, self.tool.accepts, self.tool.multi))

    def add_files(self, files: list[str]):
        ok = [f for f in files if Path(f).suffix.lower() in self.tool.accepts]
        skipped = len(files) - len(ok)
        if not ok:
            if skipped:
                self._show_error(f"{self.tool.name} doesn’t accept that file type.")
            return
        if not self.tool.multi:
            self.files, self.page_sel = [], {}
            ok = ok[:1]
        for f in ok:
            if f not in self.files:
                self.files.append(f)
                self.page_sel[f] = None
        if self.cards is not None:
            self.cards.clear()
            for f in self.files:
                self.cards.add_file(f, self._card_meta(f))
        self._refresh_list()
        self._show(ok[0])
        self._show_error(f"{skipped} file(s) skipped: this tool doesn’t accept that type." if skipped else "")
        self._update()

    def _card_meta(self, f):
        meta = file_meta(f)
        if f.lower().endswith(".pdf") and self.page_sel.get(f):
            meta = describe_pages(self.page_sel[f], pdfops.page_count(f)) + " · " + settings.file_size(f)
        return meta

    def _refresh_list(self):
        self.file_list.blockSignals(True)
        self.file_list.clear()
        for f in self.files:
            it = QListWidgetItem(QIcon(render_thumb(f, 34, 44)), f"{Path(f).name}\n{file_meta(f)}")
            it.setData(Qt.UserRole, f)
            it.setToolTip(f)
            it.setSizeHint(QSize(220, 56))
            self.file_list.addItem(it)
        if self.current in self.files:
            self.file_list.setCurrentRow(self.files.index(self.current))
        self.file_list.blockSignals(False)

    def _file_chosen(self, row):
        if 0 <= row < len(self.files):
            self._show(self.files[row])

    def _show(self, f: str):
        """Put one file in the page preview."""
        if self.grid is None:
            self.current = f
            return
        if self.current and self.tool.pages == "select" and self.current in self.page_sel:
            self.page_sel[self.current] = self._grid_selection()
        self.current = f
        ext = Path(f).suffix.lower()
        word = ext in WORD_PREVIEW_EXT
        n = self.grid.load(f) if ((ext == ".pdf" or ext in IMAGE_EXT) and self.tool.pages != "none") or word else 0
        if n:
            self.preview.setCurrentWidget(self.grid)
            if self.tool.pages == "select":
                self.grid.set_checked(self.page_sel.get(f))
            if self.tool.pages == "split":
                self._apply_split_mode()
        else:
            if self.tool.pages == "none" or ext not in (".pdf", *IMAGE_EXT):
                self.no_preview.setText("Preview isn’t available for this file type.\n"
                                        "It will be converted with its layout as it is.")
            else:
                self.no_preview.setText("This PDF is password protected, so its pages can’t be shown.\n"
                                        + ("Enter the password on the right to unlock it." if self.tool.key == "unlock"
                                           else "Use Unlock PDF first."))
            self.preview.setCurrentWidget(self.no_preview)
        if self.files:
            self.file_list.blockSignals(True)
            self.file_list.setCurrentRow(self.files.index(f))
            self.file_list.blockSignals(False)
        self._update()

    def _grid_selection(self):
        sel = self.grid.checked_pages()
        return None if len(sel) == self.grid.page_count() else sel

    def _remove_current(self):
        if self.cards is not None:
            gone = [it.data(Qt.UserRole) for it in self.cards.selectedItems()]
            self.cards.remove_selected()
        else:
            gone = [self.current]
        for f in gone:
            if f in self.files:
                self.files.remove(f)
                self.page_sel.pop(f, None)
        self.current = ""
        self._refresh_list()
        if self.files and self.grid is not None:
            self._show(self.files[0])
        self._update()

    def _sort(self):
        if self.cards is not None:
            self.cards.sortItems()
            self._cards_changed()

    def _cards_changed(self):
        self.files = self.cards.files()
        self.page_sel = {f: self.page_sel.get(f) for f in self.files}
        self._update()

    def _pick_pages(self):
        if self.cards is None:
            return
        items = self.cards.selectedItems() or ([self.cards.item(0)] if self.cards.count() == 1 else [])
        if not items:
            self._show_error("Select a file first, then choose its pages.")
            return
        f = items[0].data(Qt.UserRole)
        if not f.lower().endswith(".pdf"):
            return
        dlg = PagePicker(f, self.page_sel.get(f), self)
        if dlg.exec():
            self.page_sel[f] = dlg.pages()
            name = Path(f).name
            items[0].setText(f"{name}\n{self._card_meta(f)}")
            self._update()

    def _open_page(self, pno):
        if self.grid.doc is not None:
            PageViewer(self.grid.doc, pno, Path(self.current).name, self).exec()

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

    # ---------------------------------------------------------------- split
    def _apply_split_mode(self):
        mode = self.values().get("mode")
        self.grid.mode = "select" if mode == "select" else "split"
        self._split_preview()

    def _split_preview(self):
        if self.tool.pages != "split" or not self.grid.page_count():
            return
        v = self.values()
        n = self.grid.page_count()
        try:
            groups = pdfops.split_groups(n, v["mode"], v.get("ranges", ""), v.get("chunk", 1),
                                         self.grid.checked_pages(), v.get("separate", False))
            err = ""
        except pdfops.PdfError as e:
            groups, err = [], str(e)
        if v["mode"] == "ranges":
            self.grid.set_cut_points([g[0] for g in groups[1:]] if not err else [])
        self.grid.set_groups(groups if v["mode"] != "select" else None)
        self._split_groups = groups
        self._show_error(err)

    def _grid_changed(self):
        if self.tool.pages == "split" and self.grid.mode == "split":
            # clicked a page: a new file starts there
            text = ranges_text(self.grid.cut_points(), self.grid.page_count())
            f = self.field_by_key["ranges"]
            f.w.blockSignals(True)
            f.w.setText(text)
            f.w.blockSignals(False)
        self._split_preview()
        self._update()

    def _options_changed(self, *_):
        if self.tool.pages == "split" and self.grid is not None and self.grid.page_count():
            self._apply_split_mode()
        self._update()

    # ---------------------------------------------------------------- state
    def _show_error(self, msg: str):
        self.error.setText(msg)
        self.error.setVisible(bool(msg))

    def _update(self, *_):
        files = self.files
        tool = self.tool
        self.stack.setCurrentIndex(1 if files else 0)
        multi_view = self.grid is not None and len(files) > 1
        self.file_list.setVisible(multi_view)
        self.pick_btn.setVisible(self.cards is not None and tool.key == "merge")
        self.sort_btn.setVisible(self.cards is not None and len(files) > 1)
        self.remove_btn.setVisible(bool(files) and (tool.multi or False))
        if self.cards is not None:
            self.remove_btn.setEnabled(bool(self.cards.selectedItems()))
            self.pick_btn.setEnabled(bool(self.cards.selectedItems()) or len(files) == 1)
        values = self.values()
        for f in self.fields:
            if f.opt.visible_if:
                k, v = f.opt.visible_if
                f.box.setVisible(str(values.get(k)) == v)

        # what's loaded
        if self.cards is not None:
            pages = sum(len(self.page_sel[f]) if self.page_sel.get(f) else pdfops.page_count(f) or 1
                        for f in files)
            self.file_title.setText(f"{len(files)} file{'s' if len(files) != 1 else ''}")
            self.file_sub.setText(f"{pages} page{'s' if pages != 1 else ''} in total" if files else "")
            self.strip_info.setText("Drag to reorder" + ("  ·  double-click a PDF to choose its pages"
                                                         if tool.key == "merge" else ""))
        elif self.current:
            name = Path(self.current).name
            self.file_title.setText(name if len(files) == 1 else f"{name}  ({files.index(self.current) + 1} of {len(files)})")
            self.file_sub.setText(file_meta(self.current))
            self.strip_info.setText(self._strip_text())

        # summary + run button
        summary, ready = self._summary()
        self.summary.setText(summary)
        self.summary.setVisible(bool(summary))
        if not self.job:
            self.run_btn.setText(tool.button.format(n=len(files)))
            need = 2 if tool.key == "merge" else 1
            self.run_btn.setEnabled(len(files) >= need and ready and not self.error.isVisible())

    def _strip_text(self) -> str:
        g = self.grid
        n = g.page_count()
        if not n:
            return ""
        mode = self.tool.pages
        if mode == "select" or (mode == "split" and g.mode == "select"):
            k = len(g.checked_pages())
            return f"{k} of {n} page{'s' if n != 1 else ''} selected  ·  click to select, shift-click for a run"
        if mode == "split":
            return "Click a page to start a new file there  ·  double-click to view"
        if mode == "organize":
            return "Drag to reorder  ·  select pages to rotate or remove"
        return "Double-click a page to view it larger"

    def _summary(self) -> tuple[str, bool]:
        tool, files = self.tool, self.files
        if not files:
            return "", False
        if tool.pages == "select" and self.grid is not None and self.grid.page_count():
            sel = self._grid_selection() if self.current else None
            if self.current:
                self.page_sel[self.current] = sel
            if any(s == [] for s in self.page_sel.values()):
                return "Select at least one page.", False
            if len(files) == 1:
                n = self.grid.page_count()
                k = len(sel) if sel else n
                return f"{k} of {n} page{'s' if n != 1 else ''} will be converted.", True
        if tool.pages == "split" and self.grid is not None and self.grid.page_count():
            groups = getattr(self, "_split_groups", [])
            if not groups:
                return "", False
            if self.values().get("mode") == "ranges" and len(groups) == 1 \
                    and len(groups[0]) == self.grid.page_count():
                return "Click the page where the second file should start, or type ranges.", False
            return f"Creates {len(groups)} file{'s' if len(groups) != 1 else ''}.", True
        if tool.pages == "organize" and self.grid is not None and self.grid.page_count():
            order = self.grid.order()
            if not order:
                return "You can’t remove every page.", False
            if not self.grid.is_changed():
                return "Make a change to the pages first.", False
            removed = self.grid.page_count() - len(order)
            rotated = sum(1 for _, r in order if r)
            parts = [f"{len(order)} page{'s' if len(order) != 1 else ''}"]
            if removed:
                parts.append(f"{removed} removed")
            if rotated:
                parts.append(f"{rotated} rotated")
            return "New file: " + ", ".join(parts) + ".", True
        if tool.key == "protect":
            v = self.values()
            if not v.get("password"):
                return "Enter a password.", False
            if v.get("password") != v.get("confirm"):
                return "The two passwords don’t match yet.", False
        return "", True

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
        files = list(self.files)
        if not files:
            return
        name = ""
        if self.name_field is not None:
            name = self.name_field.text().strip() or self.tool.single_output
            if not name.lower().endswith(".pdf"):
                name += ".pdf"
        ctx = RunContext(self._out_dir_for, name)
        opts = self.values()
        if self.tool.pages == "select" and self.grid is not None and self.current:
            self.page_sel[self.current] = self._grid_selection()
        opts["_pages"] = dict(self.page_sel)
        if self.tool.pages == "split" and self.grid is not None:
            opts["_pages"] = {files[0]: self.grid.checked_pages()}
        if self.tool.pages == "organize" and self.grid is not None:
            opts["_order"] = self.grid.order()
        tool = self.tool
        started = time.time()
        self.job = Job(lambda progress: tool.run(files, opts, ctx, progress), tool.name)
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
        self.files, self.page_sel, self.current = [], {}, ""
        if self.cards is not None:
            self.cards.clear()
        self._refresh_list()
        self._show_error("")
        self._update()


class ResultPage(QWidget):
    back_to_tool = Signal(str)
    home = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(40, 56, 40, 28)
        col = QWidget()
        col.setFixedWidth(720)
        self.lay = QVBoxLayout(col)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(12)
        outer.addWidget(col, 1, Qt.AlignHCenter)
        badge = label()
        badge.setPixmap(icons.pixmap("check", theme.SUCCESS, 30, 2.2))
        badge.setFixedSize(60, 60)
        badge.setAlignment(Qt.AlignCenter)
        badge.setStyleSheet(f"background: {theme.SUCCESS_SOFT}; border-radius: 30px;")
        self.lay.addWidget(badge, 0, Qt.AlignHCenter)
        self.title = label("", "H1")
        self.title.setAlignment(Qt.AlignCenter)
        self.sub = ElidedLabel("", "Sub")
        self.sub.setAlignment(Qt.AlignCenter)
        self.lay.addWidget(self.title)
        self.lay.addWidget(self.sub)
        btns = QHBoxLayout()
        btns.setSpacing(10)
        btns.addStretch(1)
        self.open_first = button("Open", "PrimarySmall", "open", "white")
        self.open_folder = button("Show in folder", icon="folder")
        self.again = button("Do another", icon="undo")
        self.all_tools = button("All tools", icon="home")
        for b in (self.open_first, self.open_folder, self.again, self.all_tools):
            b.setMinimumHeight(40)
            btns.addWidget(b)
        btns.addStretch(1)
        self.lay.addLayout(btns)
        self.lay.addSpacing(10)
        self.list_box = QWidget()
        self.list_box.setObjectName("ResultBox")
        self.list_box.setStyleSheet(f"#ResultBox {{ background: {theme.SURFACE}; border: 1px solid {theme.BORDER}; "
                                    "border-radius: 12px; }")
        self.rows = QVBoxLayout(self.list_box)
        self.rows.setContentsMargins(6, 6, 6, 6)
        self.rows.setSpacing(0)
        self.rows.setAlignment(Qt.AlignTop)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.list_box)
        self.lay.addWidget(self.scroll)
        self.footer = label("", "Note", wrap=True)
        self.footer.setAlignment(Qt.AlignCenter)
        self.lay.addWidget(self.footer)
        self.lay.addStretch(1)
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
        secs = max(1, round(seconds))
        self.sub.setText(f"Saved to {folder}  ·  took {secs} second{'s' if secs != 1 else ''}")
        self.footer.setText(tool.footer if tool.key in ("pdf2word", "ocr") else "")
        for b in (self.open_folder, self.open_first):
            try:
                b.clicked.disconnect()
            except (RuntimeError, TypeError):
                pass
        self.open_folder.clicked.connect(lambda: show_in_folder(outs[0][0]) if outs else None)
        self.open_first.clicked.connect(lambda: open_path(outs[0][0]) if outs else None)
        self.open_first.setText("Open file" if n == 1 and Path(outs[0][0]).is_file() else "Open")
        self.open_first.setVisible(n == 1)
        while self.rows.count():
            w = self.rows.takeAt(0).widget()
            if w:
                w.setParent(None)
        for i, (path, note) in enumerate(outs):
            self.rows.addWidget(self._row(path, note, i))
        rows_h = min(5, n) * 62 + 14
        self.scroll.setFixedHeight(rows_h)
        if settings.get("open_when_done", False) and outs:
            open_path(outs[0][0])

    def _row(self, path, note, i):
        from .widgets import open_path, show_in_folder
        p = Path(path)
        row = QPushButton()
        row.setObjectName("Row")
        row.setCursor(Qt.PointingHandCursor)
        row.setToolTip(f"Open {p}")
        row.clicked.connect(lambda: open_path(path))
        h = QHBoxLayout(row)
        h.setContentsMargins(12, 0, 8, 0)
        h.setSpacing(14)
        tag = label((p.suffix.lstrip(".") or "DIR").upper()[:4])
        tag.setFixedSize(40, 40)
        tag.setAlignment(Qt.AlignCenter)
        tag.setStyleSheet(f"background: {theme.ACCENT_SOFT}; border-radius: 9px; color: {theme.ACCENT_TEXT}; "
                          "font-size: 10px; font-weight: 700;")
        h.addWidget(tag)
        col = QVBoxLayout()
        col.setSpacing(2)
        nm = ElidedLabel(p.name)
        nm.setStyleSheet("font-weight: 600;")
        meta = ElidedLabel(" · ".join(x for x in (settings.file_size(path) if p.is_file() else "Folder", note) if x),
                           "Desc")
        col.addStretch(1)
        col.addWidget(nm)
        col.addWidget(meta)
        col.addStretch(1)
        h.addLayout(col, 1)
        for w in (tag, nm, meta):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
        fb = button("", "Ghost", "folder", theme.SUB, tip="Show in folder")
        fb.clicked.connect(lambda: show_in_folder(path))
        h.addWidget(fb)
        return row
