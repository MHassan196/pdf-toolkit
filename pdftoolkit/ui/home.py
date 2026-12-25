"""Home screen: search, drop zone, category chips, tool grid and recent files."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QLineEdit, QMenu, QPushButton, QScrollArea, QVBoxLayout,
                               QWidget)

from .. import settings
from . import icons, theme
from .tools import CATEGORIES, TOOLS, tools_for_file
from .widgets import DropZone, ToolCard, button, hline, label, open_path, pick_files


class HomePage(QWidget):
    open_tool = Signal(str, list)   # tool key, files

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.category = "All"
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(40, 28, 40, 28)
        lay.setSpacing(20)

        top = QHBoxLayout()
        self.title = label("All tools", "H1")
        top.addWidget(self.title)
        top.addStretch(1)
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("Search tools   (Ctrl+K)")
        self.search.setFixedWidth(300)
        self.search.addAction(QAction(icons.icon("search", theme.MUTED, 16), "", self.search),
                              QLineEdit.LeadingPosition)
        self.search.textChanged.connect(self.refresh)
        self.search.setAccessibleName("Search tools")
        top.addWidget(self.search)
        lay.addLayout(top)
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.search.setFocus)

        drop = DropZone("Drop PDF, Word or image files here, or")
        drop.files_dropped.connect(self._files_in)
        drop.browse.connect(lambda: self._files_in(pick_files(self, set().union(*(t.accepts for t in TOOLS)))))
        lay.addWidget(drop)

        chips = QHBoxLayout()
        chips.setSpacing(6)
        self.chips = {}
        for cat in ["All"] + CATEGORIES:
            b = QPushButton(cat.replace("&", "&&"))
            b.setObjectName("Chip")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, c=cat: self.set_category(c))
            chips.addWidget(b)
            self.chips[cat] = b
        chips.addStretch(1)
        lay.addLayout(chips)

        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(10)
        self.cards = {}
        for t in TOOLS:
            c = ToolCard(t.icon, t.name, t.desc)
            c.clicked.connect(lambda _=False, k=t.key: self.open_tool.emit(k, []))
            self.cards[t.key] = c
        lay.addWidget(self.grid_host)
        self.empty = label("No tools match your search.", "Muted")
        lay.addWidget(self.empty)

        rec_head = QHBoxLayout()
        rec_head.addWidget(label("Recent", "H2"))
        rec_head.addStretch(1)
        self.see_all = button("See all", "Link")
        rec_head.addWidget(self.see_all)
        lay.addLayout(rec_head)
        self.recent_box = QVBoxLayout()
        self.recent_box.setSpacing(0)
        lay.addLayout(self.recent_box)
        lay.addStretch(1)
        self.set_category("All")

    # ---------------------------------------------------------------- filtering

    def set_category(self, cat: str):
        self.category = cat
        for c, b in self.chips.items():
            b.setChecked(c == cat)
        self.title.setText("All tools" if cat == "All" else cat)
        self.refresh()

    def refresh(self):
        q = self.search.text().strip().lower()
        shown = [t for t in TOOLS
                 if (self.category == "All" or t.category == self.category)
                 and (not q or q in t.name.lower() or q in t.desc.lower() or q in t.category.lower())]
        while self.grid.count():
            self.grid.takeAt(0).widget().setParent(None)
        for i, t in enumerate(shown):
            self.grid.addWidget(self.cards[t.key], i // 4, i % 4)
        for col in range(4):
            self.grid.setColumnStretch(col, 1)
        self.empty.setVisible(not shown)
        self.refresh_recent()

    def refresh_recent(self):
        while self.recent_box.count():
            w = self.recent_box.takeAt(0).widget()
            if w:
                w.setParent(None)
        items = [i for i in settings.recent() if Path(i["path"]).exists()][:4]
        if not items:
            self.recent_box.addWidget(label("Files you make will show up here.", "Muted"))
            return
        for it in items:
            self.recent_box.addWidget(recent_row(it))

    def showEvent(self, e):
        self.refresh_recent()
        super().showEvent(e)

    # ---------------------------------------------------------------- dropped files

    def _files_in(self, files: list[str]):
        if not files:
            return
        options = tools_for_file(files[0])
        if not options:
            return
        menu = QMenu(self)
        menu.addSection(f"What should we do with {Path(files[0]).name}"
                        + (f" and {len(files) - 1} more" if len(files) > 1 else "") + "?")
        for t in options:
            a = menu.addAction(icons.icon(t.icon, "#C3C8D0", 16), t.name)
            a.triggered.connect(lambda _=False, k=t.key: self.open_tool.emit(k, files))
        menu.exec(self.cursor().pos())


def recent_row(it: dict) -> QWidget:
    from .tools import BY_KEY
    row = QPushButton()
    row.setObjectName("Ghost")
    row.setCursor(Qt.PointingHandCursor)
    row.setFixedHeight(42)
    row.setStyleSheet(f"QPushButton {{ border-top: 1px solid {theme.BORDER}; border-radius: 0; text-align: left; }}")
    p = Path(it["path"])
    lay = QHBoxLayout(row)
    lay.setContentsMargins(4, 0, 4, 0)
    lay.setSpacing(14)
    ext = label((p.suffix.lstrip(".") or "DIR").upper()[:4])
    ext.setFixedWidth(44)
    ext.setStyleSheet(f"color: {theme.ACCENT_TEXT}; font-size: 11px; font-weight: 600;")
    name = label(p.name)
    tool = BY_KEY.get(it.get("tool", ""))
    t = label(tool.name if tool else "", "Muted")
    t.setFixedWidth(200)
    when = label(settings.ago(it.get("time", 0)), "Muted")
    when.setFixedWidth(110)
    when.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    for w in (ext, name, t, when):
        w.setAttribute(Qt.WA_TransparentForMouseEvents)
    lay.addWidget(ext)
    lay.addWidget(name, 1)
    lay.addWidget(t)
    lay.addWidget(when)
    row.setToolTip(str(p))
    row.clicked.connect(lambda: open_path(str(p)))
    return row
