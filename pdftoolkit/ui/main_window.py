"""Main window: a sidebar (brand, tool search, Home, Recent, every tool by category, Settings) beside the
page stack."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QHBoxLayout, QLineEdit, QMainWindow, QMessageBox, QPushButton, QScrollArea,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import APP_NAME, settings
from . import icons, theme
from .busy import BusyOverlay
from .editor import EditorPage
from .home import HomePage
from .other_pages import RecentPage, SettingsPage
from .tool_page import ResultPage, ToolPage
from .tools import BY_KEY, CATEGORIES, CATEGORY_TITLES, TOOLS
from .watermark_page import WatermarkPage
from .widgets import hline, label


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(1100, 660)
        self.resize(1360, 860)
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
        self.home.show_recent.connect(lambda: self.go("recent"))
        self.result = ResultPage()
        self.result.back_to_tool.connect(lambda k: self.open_tool(k, [], clear=True))
        self.result.home.connect(lambda: self.go("home"))
        self.recent = RecentPage()
        self.settings_page = SettingsPage()
        self.editor = EditorPage()
        self.editor.back.connect(lambda: self.go("home"))
        self.editor.saved.connect(lambda p: settings.add_recent([p], "edit"))
        self.watermark = WatermarkPage()
        self.watermark.finished.connect(self.show_result)
        self.watermark.back.connect(lambda: self.go("home"))
        for w in (self.home, self.result, self.recent, self.settings_page, self.editor, self.watermark):
            self.stack.addWidget(w)
        self.tool_pages: dict[str, ToolPage] = {}
        self.go("home")
        # covers the whole window while any job runs: no navigating away until it's done
        self.busy = BusyOverlay(self)

    def _sidebar(self):
        side = QWidget()
        side.setObjectName("Sidebar")
        side.setFixedWidth(248)
        v = QVBoxLayout(side)
        v.setContentsMargins(14, 18, 14, 14)
        v.setSpacing(4)

        brand = QPushButton()
        brand.setObjectName("Ghost")
        brand.setCursor(Qt.PointingHandCursor)
        brand.setToolTip("Home")
        brand.setFixedHeight(44)
        bl = QHBoxLayout(brand)
        bl.setContentsMargins(6, 0, 6, 0)
        bl.setSpacing(10)
        logo = label()
        logo.setFixedSize(30, 30)
        logo.setPixmap(icons.pixmap("file", "white", 16, 2.4))
        logo.setAlignment(Qt.AlignCenter)
        logo.setStyleSheet(f"background: {theme.ACCENT}; border-radius: 8px;")
        name = label(APP_NAME, "Brand")
        for w in (logo, name):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
            bl.addWidget(w)
        bl.addStretch(1)
        brand.clicked.connect(lambda: self.go("home"))
        v.addWidget(brand)
        v.addSpacing(10)

        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("Search tools…   Ctrl+K")
        self.search.addAction(QAction(icons.icon("search", theme.MUTED, 16), "", self.search),
                              QLineEdit.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Search tools")
        self.search.textChanged.connect(self._search)
        self.search.returnPressed.connect(self._search_enter)
        v.addWidget(self.search)
        QShortcut(QKeySequence("Ctrl+K"), self, activated=lambda: (self.search.setFocus(), self.search.selectAll()))
        v.addSpacing(12)

        self.nav_group = QButtonGroup(self)
        self.nav = {}

        def nav_button(key, text, ic):
            b = QPushButton(text)
            b.setObjectName("Nav")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setIcon(icons.icon(ic, theme.SUB, 18, active=theme.ACCENT))
            b.setIconSize(QSize(18, 18))
            self.nav_group.addButton(b)
            self.nav[key] = b
            return b

        for key, text, ic in (("home", "Home", "home"), ("recent", "Recent files", "clock")):
            b = nav_button(key, text, ic)
            b.clicked.connect(lambda _=False, k=key: self.go(k))
            v.addWidget(b)

        # every tool, grouped: one click away from anywhere
        tools_box = QWidget()
        tv = QVBoxLayout(tools_box)
        tv.setContentsMargins(0, 0, 4, 0)
        tv.setSpacing(2)
        for cat in CATEGORIES:
            tv.addSpacing(12)
            tv.addWidget(label(CATEGORY_TITLES[cat].upper(), "NavGroup"))
            tv.addSpacing(2)
            for t in (t for t in TOOLS if t.category == cat):
                b = nav_button("tool:" + t.key, t.name.replace("&", "&&"), t.icon)
                b.setToolTip(t.desc)
                b.clicked.connect(lambda _=False, k=t.key: self.open_tool(k, []))
                tv.addWidget(b)
        tv.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidget(tools_box)
        v.addWidget(scroll, 1)

        v.addWidget(hline())
        v.addSpacing(6)
        b = nav_button("settings", "Settings", "settings")
        b.clicked.connect(lambda: self.go("settings"))
        v.addWidget(b)
        foot = label("Free · works offline · files stay on this PC", "Muted")
        foot.setWordWrap(True)
        foot.setContentsMargins(10, 6, 4, 0)
        v.addWidget(foot)
        return side

    # ---------------------------------------------------------------- navigation
    def _mark(self, key: str | None):
        b = self.nav.get(key) if key else None
        if b:
            b.setChecked(True)
        else:
            self.nav_group.setExclusive(False)
            for x in self.nav.values():
                x.setChecked(False)
            self.nav_group.setExclusive(True)

    def _leave_editor(self) -> bool:
        """Leaving Edit PDF: ask about unsaved changes, then close the file so the editor starts empty
        next time. False when the user chose to stay."""
        if self.stack.currentWidget() is not self.editor:
            return True
        if not self.editor.confirm_close():
            return False
        self.editor.close_file(ask=False)
        return True

    def go(self, key: str):
        if not self._leave_editor():
            return
        page = {"home": self.home, "recent": self.recent, "settings": self.settings_page}[key]
        self.stack.setCurrentWidget(page)
        self._mark(key)

    def _search(self, text):
        if self.stack.currentWidget() is not self.home and text:
            if not self._leave_editor():
                return
            self.stack.setCurrentWidget(self.home)
            self._mark("home")
        self.home.set_query(text)

    def _search_enter(self):
        key = self.home.first_match()
        if key:
            self.search.clear()
            self.open_tool(key, [])

    def open_tool(self, key: str, files: list, clear: bool = False):
        tool = BY_KEY[key]
        staying = tool.page == "editor" and self.stack.currentWidget() is self.editor
        if not staying and not self._leave_editor():
            return
        if tool.page == "editor":
            self.stack.setCurrentWidget(self.editor)
            if files:
                self.editor.load(files[0])
            self.editor.set_tool("sign" if key == "sign" else "edit_text")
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
                page.back.connect(lambda: self.go("home"))
                self.tool_pages[key] = page
                self.stack.addWidget(page)
            if clear:
                page.clear()
            if files:
                page.add_files(files)
            self.stack.setCurrentWidget(page)
        self._mark("tool:" + key)

    def show_result(self, tool, outs, seconds):
        self.result.show_result(tool, outs, seconds)
        self.stack.setCurrentWidget(self.result)
        self._mark(None)

    def closeEvent(self, e):
        if self.busy.busy():
            job = self.busy.current()
            r = QMessageBox.question(self, APP_NAME, f"“{job.title}” is still running. Stop it and close?",
                                     QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if r != QMessageBox.Yes:
                e.ignore()
                return
            for j in list(self.busy.jobs):
                j.cancel()
        if self.editor.confirm_close():
            e.accept()
        else:
            e.ignore()
