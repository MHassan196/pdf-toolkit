"""Recent files and Settings screens."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from .. import APP_NAME, VERSION, settings
from ..core import ocr
from ..paths import data_dir, find_soffice
from .home import recent_row
from .widgets import Toggle, button, hline, label, open_path


class RecentPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        v = QVBoxLayout(self)
        v.setContentsMargins(40, 28, 40, 28)
        v.setSpacing(18)
        head = QHBoxLayout()
        head.addWidget(label("Recent files", "H1"))
        head.addStretch(1)
        clear = button("Clear history", icon="trash")
        clear.clicked.connect(self._clear)
        head.addWidget(clear)
        v.addLayout(head)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        host = QWidget()
        self.rows = QVBoxLayout(host)
        self.rows.setSpacing(0)
        self.rows.setAlignment(Qt.AlignTop)
        scroll.setWidget(host)
        v.addWidget(scroll, 1)

    def showEvent(self, e):
        self.refresh()
        super().showEvent(e)

    def refresh(self):
        while self.rows.count():
            w = self.rows.takeAt(0).widget()
            if w:
                w.setParent(None)
        items = [i for i in settings.recent() if Path(i["path"]).exists()]
        if not items:
            self.rows.addWidget(label("Nothing yet. Files you create will be listed here.", "Muted"))
        for it in items:
            self.rows.addWidget(recent_row(it))

    def _clear(self):
        settings.clear_recent()
        self.refresh()


class PathRow(QWidget):
    def __init__(self, title: str, key: str, finder, missing_text: str, url: str, file_filter: str, parent=None):
        super().__init__(parent)
        self.key, self.finder, self.missing_text, self.file_filter = key, finder, missing_text, file_filter
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(7)
        v.addWidget(label(title, "H2"))
        row = QHBoxLayout()
        self.field = QLineEdit()
        self.field.setReadOnly(True)
        self.field.setAccessibleName(title)
        row.addWidget(self.field, 1)
        change = button("Change…")
        change.clicked.connect(self._choose)
        reset = button("Detect")
        reset.clicked.connect(self._reset)
        row.addWidget(change)
        row.addWidget(reset)
        v.addLayout(row)
        self.state = label("", "Note", wrap=True)
        v.addWidget(self.state)
        self.get = button("Download it free", "Link")
        self.get.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(url)))
        v.addWidget(self.get, 0, Qt.AlignLeft)
        self.refresh()

    def refresh(self):
        found = self.finder(settings.get(self.key) or None)
        self.field.setText(found or "")
        self.state.setText("Found and ready." if found else self.missing_text)
        self.get.setVisible(not found)

    def _choose(self):
        f, _ = QFileDialog.getOpenFileName(self, "Find the program", "", self.file_filter)
        if f:
            settings.put(self.key, f)
            self.refresh()

    def _reset(self):
        settings.put(self.key, "")
        self.refresh()


class SettingsPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        host = QWidget()
        scroll.setWidget(host)
        v = QVBoxLayout(host)
        v.setContentsMargins(40, 28, 40, 28)
        v.setSpacing(20)
        host.setMaximumWidth(760)
        v.addWidget(label("Settings", "H1"))

        v.addWidget(label("Saving", "H2"))
        row = QHBoxLayout()
        self.out = QLineEdit(settings.get("output_dir", "") or "")
        self.out.setPlaceholderText("Same folder as the original file")
        self.out.setReadOnly(True)
        self.out.setAccessibleName("Default folder for new files")
        row.addWidget(self.out, 1)
        ch = button("Choose…")
        ch.clicked.connect(self._choose_out)
        same = button("Use original folder")
        same.clicked.connect(self._same_folder)
        row.addWidget(ch)
        row.addWidget(same)
        v.addLayout(row)
        self.open_done = Toggle("Open the new file when a job finishes", bool(settings.get("open_when_done", False)))
        self.open_done.toggled.connect(lambda on: settings.put("open_when_done", on))
        v.addWidget(self.open_done)
        v.addWidget(hline())

        v.addWidget(label("OCR languages", "H2"))
        self.langs = label("", "Sub", wrap=True)
        v.addWidget(self.langs)
        v.addWidget(label("Add more languages from the OCR tool (free download, about 1–10 MB each).", "Note",
                          wrap=True))
        langs = button("Open OCR languages folder", icon="folder")
        langs.clicked.connect(lambda: open_path(str(ocr.tessdata_dir())))
        v.addWidget(langs, 0, Qt.AlignLeft)
        v.addWidget(hline())
        self.so = PathRow("Word to PDF (LibreOffice)", "soffice_path", find_soffice,
                          "Not found. Word to PDF needs LibreOffice, which is free.",
                          "https://www.libreoffice.org/download/download/", "soffice.exe (soffice.exe)")
        v.addWidget(self.so)
        v.addWidget(hline())

        v.addWidget(label("About", "H2"))
        v.addWidget(label(f"{APP_NAME} {VERSION}. Free and open source. Works offline: your files never leave "
                          "this computer.", "Sub", wrap=True))
        v.addWidget(label("Built with PySide6 (Qt), PyMuPDF (with Tesseract OCR), python-docx and LibreOffice. "
                          "Licensed under the GNU AGPL v3.", "Note", wrap=True))
        logs = button("Open app data folder", icon="folder")
        logs.clicked.connect(lambda: open_path(str(data_dir())))
        v.addWidget(logs, 0, Qt.AlignLeft)
        v.addStretch(1)

    def showEvent(self, e):
        self.langs.setText("Installed: " + ", ".join(ocr.LANG_NAMES.get(c, c) for c in ocr.installed_languages()))
        self.so.refresh()
        super().showEvent(e)

    def _choose_out(self):
        d = QFileDialog.getExistingDirectory(self, "Save new files to")
        if d:
            settings.put("output_dir", d)
            settings.put("use_output_dir", True)
            self.out.setText(d)

    def _same_folder(self):
        settings.put("use_output_dir", False)
        settings.put("output_dir", "")
        self.out.setText("")
