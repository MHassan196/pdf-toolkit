"""Home screen: drop zone, tools grouped by task (responsive grid) and recent files."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from .. import settings
from . import theme
from .tools import CATEGORIES, CATEGORY_TITLES, TOOLS, tools_for_file
from .widgets import (DropZone, ElidedLabel, ToolCard, button, hline, icon_tile, label, open_path, pick_files,
                      render_thumb)

CARD_MIN = 230
GAP = 16


class CardGrid(QWidget):
    """Cards in as many equal columns as fit (1-4)."""

    def __init__(self, cards: list[QWidget], parent=None):
        super().__init__(parent)
        self.cards = cards
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(GAP)
        self.grid.setVerticalSpacing(GAP)
        self.cols = 0
        self.visible_cards = list(cards)
        self._relayout(4)

    def set_visible_cards(self, cards):
        self.visible_cards = cards
        self._relayout(self.cols or 4, force=True)

    def resizeEvent(self, e):
        cols = max(1, min(4, (self.width() + GAP) // (CARD_MIN + GAP)))
        if cols != self.cols:
            self._relayout(cols)
        # equal columns in every section, even when a row isn't full
        cw = max(1, (self.width() - GAP * (cols - 1)) // cols)
        for col in range(4):
            self.grid.setColumnMinimumWidth(col, cw if col < cols else 0)
        super().resizeEvent(e)

    def _relayout(self, cols, force=False):
        if cols == self.cols and not force:
            return
        self.cols = cols
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w is not None and w not in self.cards:
                w.deleteLater()
        for c in self.cards:
            c.setVisible(c in self.visible_cards)
        for i, c in enumerate(self.visible_cards):
            self.grid.addWidget(c, i // cols, i % cols)
        # keep every column (and its spacing) even when the last row isn't full
        n = len(self.visible_cards)
        for i in range(n, -(-n // cols) * cols):
            filler = QWidget()
            filler.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            self.grid.addWidget(filler, i // cols, i % cols)
        for col in range(4):
            self.grid.setColumnStretch(col, 1 if col < cols else 0)


class HomePage(QWidget):
    open_tool = Signal(str, list)   # tool key, files
    show_recent = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        body = QWidget()
        body.setObjectName("Page")
        scroll.setWidget(body)
        centre = QHBoxLayout(body)
        centre.setContentsMargins(44, 34, 44, 40)
        col = QWidget()
        col.setMaximumWidth(1160)
        centre.addWidget(col, 1)
        lay = QVBoxLayout(col)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        lay.addWidget(label("FREE · OFFLINE · PRIVATE", "Eyebrow"))
        lay.addSpacing(6)
        lay.addWidget(label("Every PDF tool you need, on your PC", "Hero"))
        lay.addSpacing(6)
        lay.addWidget(label("Convert, organise, edit, sign and protect PDFs. Nothing is uploaded and nothing "
                            "costs money.", "Sub", wrap=True))
        lay.addSpacing(22)
        drop = DropZone("Drop a PDF, Word file or image here, or", "We’ll suggest the tools that fit it",
                        height=150)
        drop.files_dropped.connect(self._files_in)
        drop.browse.connect(lambda: self._files_in(pick_files(self, set().union(*(t.accepts for t in TOOLS)))))
        lay.addWidget(drop)
        lay.addSpacing(30)

        # category tabs over one grid of every tool
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(0)
        self.tab_group = QButtonGroup(self)
        self.tabs = {}
        for key, text in [("all", "All tools")] + [(c, CATEGORY_TITLES[c]) for c in CATEGORIES]:
            b = QPushButton(text.replace("&", "&&"))
            b.setObjectName("Tab")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self._set_tab(k))
            self.tab_group.addButton(b)
            self.tabs[key] = b
            head.addWidget(b)
        head.addStretch(1)
        lay.addLayout(head)
        lay.addWidget(hline())
        lay.addSpacing(18)
        self.cards = []
        for t in TOOLS:
            c = ToolCard(t.icon, t.name, t.desc, t.category)
            c.clicked.connect(lambda _=False, k=t.key: self.open_tool.emit(k, []))
            c.tool = t
            self.cards.append(c)
        self.grid = CardGrid(self.cards)
        lay.addWidget(self.grid)
        self.empty = label("No tools match your search.", "Muted")
        self.empty.hide()
        lay.addWidget(self.empty)
        self.tab = "all"
        self.query = ""
        self.tabs["all"].setChecked(True)
        # kept for callers that look at sections
        self.sections = [(None, self.grid, self.cards)]

        lay.addSpacing(34)
        rec_head = QHBoxLayout()
        rec_head.setContentsMargins(0, 0, 0, 0)
        rec_head.addWidget(label("Recent files", "SectionTitle"))
        rec_head.addStretch(1)
        self.see_all = button("See all", "Link")
        self.see_all.clicked.connect(self.show_recent.emit)
        rec_head.addWidget(self.see_all)
        lay.addLayout(rec_head)
        lay.addSpacing(10)
        box = QFrame()
        box.setObjectName("Box")
        self.recent_box = QVBoxLayout(box)
        self.recent_box.setContentsMargins(8, 8, 8, 8)
        self.recent_box.setSpacing(0)
        lay.addWidget(box)
        lay.addStretch(1)

    # ---------------------------------------------------------------- tabs and search
    def _set_tab(self, key: str):
        self.tab = key
        self.tabs[key].setChecked(True)
        self._filter()

    def set_query(self, q: str):
        self.query = q.strip().lower()
        if self.query and self.tab != "all":
            self._set_tab("all")
            return
        self._filter()

    def _filter(self):
        q = self.query
        shown = [c for c in self.cards
                 if (self.tab == "all" or c.tool.category == self.tab)
                 and (not q or q in c.tool.name.lower() or q in c.tool.desc.lower() or q in c.tool.category.lower())]
        self.grid.set_visible_cards(shown)
        self.grid.setVisible(bool(shown))
        self.empty.setVisible(not shown)

    def first_match(self) -> str | None:
        return self.grid.visible_cards[0].tool.key if self.grid.visible_cards else None

    # ---------------------------------------------------------------- recent
    def refresh_recent(self):
        while self.recent_box.count():
            w = self.recent_box.takeAt(0).widget()
            if w:
                w.setParent(None)
        items = [i for i in settings.recent() if Path(i["path"]).exists()][:5]
        self.see_all.setVisible(bool(items))
        if not items:
            empty = label("Files you create will show up here.", "Muted")
            empty.setContentsMargins(10, 12, 10, 12)
            self.recent_box.addWidget(empty)
            return
        for i, it in enumerate(items):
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
        dlg = ToolChooser(files, options, self)
        if dlg.exec() and dlg.choice:
            self.open_tool.emit(dlg.choice, files)


class ToolChooser(QDialog):
    """After a drop: show the file and the tools that can open it."""

    def __init__(self, files, tools, parent=None):
        super().__init__(parent)
        self.choice = None
        self.setWindowTitle("Choose a tool")
        self.setMinimumWidth(640)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 22, 24, 22)
        v.setSpacing(16)
        top = QHBoxLayout()
        top.setSpacing(16)
        thumb = QLabel()
        thumb.setPixmap(render_thumb(files[0], 84, 108))
        top.addWidget(thumb)
        info = QVBoxLayout()
        info.setSpacing(4)
        info.addStretch(1)
        name = Path(files[0]).name + (f"  + {len(files) - 1} more" if len(files) > 1 else "")
        n = ElidedLabel(name)
        n.setStyleSheet(f"font-family: {theme.HEAD}; font-size: 16px; font-weight: 600;")
        info.addWidget(n)
        info.addWidget(label("What would you like to do with it?", "Sub"))
        info.addStretch(1)
        top.addLayout(info, 1)
        v.addLayout(top)
        grid = QGridLayout()
        grid.setSpacing(10)
        for i, t in enumerate(tools):
            c = ToolCard(t.icon, t.name, t.desc, t.category, compact=True)
            c.clicked.connect(lambda _=False, k=t.key: self._pick(k))
            grid.addWidget(c, i // 2, i % 2)
        v.addLayout(grid)
        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)
        v.addWidget(cancel, 0, Qt.AlignRight)

    def _pick(self, key):
        self.choice = key
        self.accept()


def recent_row(it: dict) -> QWidget:
    from .tools import BY_KEY
    row = QPushButton()
    row.setObjectName("Row")
    row.setCursor(Qt.PointingHandCursor)
    p = Path(it["path"])
    lay = QHBoxLayout(row)
    lay.setContentsMargins(10, 0, 12, 0)
    lay.setSpacing(14)
    ext = label((p.suffix.lstrip(".") or "DIR").upper()[:4])
    ext.setFixedSize(40, 40)
    ext.setAlignment(Qt.AlignCenter)
    ext.setStyleSheet(f"background: {theme.ACCENT_SOFT}; color: {theme.ACCENT_TEXT}; border-radius: 9px; "
                      "font-size: 10px; font-weight: 700;")
    col = QVBoxLayout()
    col.setSpacing(2)
    name = ElidedLabel(p.name)
    name.setStyleSheet("font-weight: 600;")
    tool = BY_KEY.get(it.get("tool", ""))
    sub = ElidedLabel(" · ".join(x for x in (tool.name if tool else "", str(p.parent)) if x), "Desc")
    col.addStretch(1)
    col.addWidget(name)
    col.addWidget(sub)
    col.addStretch(1)
    when = label(settings.ago(it.get("time", 0)), "Muted")
    when.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    for w in (ext, name, sub, when):
        w.setAttribute(Qt.WA_TransparentForMouseEvents)
    lay.addWidget(ext)
    lay.addLayout(col, 1)
    lay.addWidget(when)
    row.setToolTip(f"Open {p}")
    row.clicked.connect(lambda: open_path(str(p)))
    return row
