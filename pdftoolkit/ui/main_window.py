"""Main window: sidebar navigation and the page stack."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (QButtonGroup, QHBoxLayout, QMainWindow, QPushButton, QStackedWidget, QVBoxLayout,
                               QWidget)

from .. import APP_NAME, settings
from . import icons, theme
from .editor import EditorPage
from .home import HomePage
from .other_pages import RecentPage, SettingsPage
from .tool_page import ResultPage, ToolPage
from .tools import BY_KEY
from .watermark_page import WatermarkPage
from .widgets import label

NAV = [  # label, icon, home category or page key
    ("Home", "home", "All"),
    ("Convert", "convert", "Convert"),
    ("Organize", "organize", "Organize"),
    ("Edit & sign", "edit", "Edit & sign"),
    ("Watermark", "drop", "Watermark"),
    ("Security", "shield", "Security"),
    ("OCR", "scan", "ocr"),
    ("Recent files", "clock", "recent"),
]


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(1100, 700)
        self.resize(1280, 820)
        central = QWidget()
        self.setCentralWidget(central)
        h = QHBoxLayout(central)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(self._sidebar())
        self.stack = QStackedWidget()
        h.addWidget(self.stack, 1)

        self.home = HomePage()
        self.home.open_tool.connect(self.open_tool)
        self.home.see_all.clicked.connect(lambda: self._nav_to("recent"))
        self.result = ResultPage()
        self.result.back_to_tool.connect(lambda k: self.open_tool(k, [], clear=True))
        self.result.home.connect(lambda: self._nav_to("All"))
        self.recent = RecentPage()
        self.settings_page = SettingsPage()
        self.editor = EditorPage()
        self.editor.back.connect(lambda: self._nav_to("All"))
        self.editor.saved.connect(lambda p: settings.add_recent([p], "edit"))
        self.watermark = WatermarkPage()
        self.watermark.finished.connect(self.show_result)
        for w in (self.home, self.result, self.recent, self.settings_page, self.editor, self.watermark):
            self.stack.addWidget(w)
        self.tool_pages: dict[str, ToolPage] = {}
        self._nav_to("All")

    def _sidebar(self):
        side = QWidget()
        side.setObjectName("Sidebar")
        side.setFixedWidth(220)
        v = QVBoxLayout(side)
        v.setContentsMargins(12, 22, 12, 16)
        v.setSpacing(2)
        brand = QHBoxLayout()
        brand.setContentsMargins(12, 0, 0, 20)
        brand.setSpacing(10)
        logo = label()
        logo.setFixedSize(22, 22)
        logo.setPixmap(icons.pixmap("file", "white", 14, 2.4))
        logo.setAlignment(Qt.AlignCenter)
        logo.setStyleSheet(f"background: {theme.ACCENT}; border-radius: 6px;")
        brand.addWidget(logo)
        brand.addWidget(label(APP_NAME, "Brand"))
        brand.addStretch(1)
        v.addLayout(brand)
        self.nav_group = QButtonGroup(self)
        self.nav_buttons = {}
        for text, ic, target in NAV:
            b = self._nav_button(text, ic)
            b.clicked.connect(lambda _=False, t=target: self._nav_to(t))
            v.addWidget(b)
            self.nav_buttons[target] = b
        v.addStretch(1)
        s = self._nav_button("Settings", "settings")
        s.clicked.connect(lambda: self._nav_to("settings"))
        self.nav_buttons["settings"] = s
        v.addWidget(s)
        note = label("●  Offline · free & open source", "Muted")
        note.setStyleSheet(f"color: {theme.MUTED}; font-size: 11px; padding: 12px 12px 0 12px;")
        v.addWidget(note)
        return side

    def _nav_button(self, text, ic):
        b = QPushButton(text.replace("&", "&&"))  # a single & would become a keyboard-shortcut underline
        b.setObjectName("Nav")
        b.setCheckable(True)
        b.setIcon(icons.icon(ic, theme.SUB, 17, active=theme.ACCENT_TEXT))
        b.setIconSize(QSize(17, 17))
        b.setCursor(Qt.PointingHandCursor)
        self.nav_group.addButton(b)
        return b

    # ---------------------------------------------------------------- navigation

    def _check_nav(self, key):
        b = self.nav_buttons.get(key)
        if b:
            b.setChecked(True)
        else:
            self.nav_group.setExclusive(False)
            for x in self.nav_buttons.values():
                x.setChecked(False)
            self.nav_group.setExclusive(True)

    def _nav_to(self, target: str):
        if target == "recent":
            self.stack.setCurrentWidget(self.recent)
        elif target == "settings":
            self.stack.setCurrentWidget(self.settings_page)
        elif target == "ocr":
            self.open_tool("ocr", [])
            return
        else:
            self.home.set_category(target)
            self.stack.setCurrentWidget(self.home)
        self._check_nav(target)

    def open_tool(self, key: str, files: list, clear: bool = False):
        tool = BY_KEY[key]
        nav_key = {"Convert": "Convert", "Organize": "Organize", "Edit & sign": "Edit & sign",
                   "Watermark": "Watermark", "Security": "Security", "OCR": "ocr"}[tool.category]
        if tool.page == "editor":
            self.stack.setCurrentWidget(self.editor)
            if files:
                self.editor.load(files[0])
            self.editor.set_tool("sign" if key == "sign" else "edit_text")
            if not self.editor.doc and not files:
                pass  # the editor shows its own drop zone
        elif tool.page == "watermark":
            self.stack.setCurrentWidget(self.watermark)
            self.watermark.set_mode("add" if key == "wm_add" else "remove")
            if files:
                self.watermark.load(files[0])
        else:
            page = self.tool_pages.get(key)
            if page is None:
                page = ToolPage(tool)
                page.finished.connect(self.show_result)
                self.tool_pages[key] = page
                self.stack.addWidget(page)
            if clear:
                page.clear()
            if files:
                page.add_files(files)
            self.stack.setCurrentWidget(page)
        self._check_nav(nav_key)

    def show_result(self, tool, outs, seconds):
        self.result.show_result(tool, outs, seconds)
        self.stack.setCurrentWidget(self.result)
        self._check_nav("ocr" if tool.category == "OCR" else tool.category)

    def closeEvent(self, e):
        if self.editor.confirm_close():
            e.accept()
        else:
            e.ignore()
