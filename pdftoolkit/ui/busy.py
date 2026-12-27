"""The app-wide busy overlay: while any job runs, the main window is dimmed and a card shows the task, its
progress and Cancel. Nothing else in the window takes clicks, keys or shortcuts until the job ends."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QProgressBar,
                               QVBoxLayout, QWidget)

from . import theme
from .widgets import button, label
from .worker import Job, hub

# input that could change the screen behind the overlay
_BLOCKED = {QEvent.KeyPress, QEvent.KeyRelease, QEvent.Shortcut, QEvent.ShortcutOverride, QEvent.MouseButtonPress,
            QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick, QEvent.Wheel, QEvent.ContextMenu,
            QEvent.DragEnter, QEvent.DragMove, QEvent.Drop}


REVEAL_MS = 180     # jobs shorter than this only block input; longer ones show the card


class Spinner(QWidget):
    """An indigo arc turning on a soft track."""

    def __init__(self, size: int = 44, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.angle = 0
        self.timer = QTimer(self, interval=16, timeout=self._tick)

    def _tick(self):
        self.angle = (self.angle + 6) % 360
        self.update()

    def showEvent(self, e):
        self.timer.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(4, 4, self.width() - 8, self.height() - 8)
        p.setPen(QPen(QColor(theme.ACCENT_SOFT), 4))
        p.drawEllipse(r)
        p.setPen(QPen(QColor(theme.ACCENT), 4, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(r, -self.angle * 16, 100 * 16)


class BusyOverlay(QWidget):
    """Covers its parent (the main window). Shows itself while a Job runs."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("BusyOverlay")
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.jobs: list[Job] = []
        self.revealed = False                  # quick jobs block input but never flash the card
        self.reveal_timer = QTimer(self, singleShot=True, interval=REVEAL_MS, timeout=self._reveal)
        self.hide()

        outer = QVBoxLayout(self)
        outer.setAlignment(Qt.AlignCenter)
        self.card = QFrame()
        self.card.setObjectName("BusyCard")
        self.card.setFixedWidth(400)
        self.card.setStyleSheet(f"QFrame#BusyCard {{ background: {theme.SURFACE}; border: 1px solid {theme.BORDER};"
                                f" border-radius: 16px; }}")
        shadow = QGraphicsDropShadowEffect(self.card)
        shadow.setBlurRadius(48)
        shadow.setOffset(0, 12)
        shadow.setColor(QColor(16, 24, 40, 60))
        self.card.setGraphicsEffect(shadow)
        outer.addWidget(self.card)

        v = QVBoxLayout(self.card)
        v.setContentsMargins(28, 28, 28, 24)
        v.setSpacing(0)
        self.spinner = Spinner()
        v.addWidget(self.spinner, 0, Qt.AlignHCenter)
        v.addSpacing(18)
        self.title = label("", "H2")
        self.title.setAlignment(Qt.AlignCenter)
        self.title.setWordWrap(True)
        v.addWidget(self.title)
        v.addSpacing(6)
        self.message = label("", "Sub", wrap=True)
        self.message.setAlignment(Qt.AlignCenter)
        self.message.setMinimumHeight(20)
        v.addWidget(self.message)
        v.addSpacing(18)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setAccessibleName("Progress")
        row.addWidget(self.bar, 1)
        self.pct = label("", "Muted")
        self.pct.setFixedWidth(36)
        self.pct.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        row.addWidget(self.pct)
        v.addLayout(row)
        v.addSpacing(20)
        self.cancel_btn = button("Cancel", tip="Stop this task (Esc)")
        self.cancel_btn.setMinimumWidth(120)
        self.cancel_btn.clicked.connect(self.cancel)
        v.addWidget(self.cancel_btn, 0, Qt.AlignHCenter)

        h = hub()
        h.started.connect(self._started)
        h.progress.connect(self._progress)
        h.finished.connect(self._finished)
        parent.installEventFilter(self)          # follow the window's size

    # ---------------------------------------------------------------- jobs
    def busy(self) -> bool:
        return bool(self.jobs)

    def current(self) -> Job | None:
        return self.jobs[-1] if self.jobs else None

    def _started(self, job: Job):
        if job.finished or job in self.jobs:
            return
        self.jobs.append(job)
        if len(self.jobs) == 1:
            self._focus_before = QApplication.focusWidget()
            QApplication.instance().installEventFilter(self)
            self.setGeometry(self.parentWidget().rect())
            self.revealed = False
            self.card.hide()
            self.raise_()
            self.show()
            self.setFocus()
            self.setCursor(Qt.BusyCursor)
            self.reveal_timer.start()
        self._refresh()

    def _reveal(self):
        if self.jobs:
            self.revealed = True
            self.card.show()
            self.update()

    def _progress(self, job: Job, pct: int, msg: str):
        if job is self.current():
            self._refresh()

    def _finished(self, job: Job):
        if job in self.jobs:
            self.jobs.remove(job)
        if self.jobs:
            self._refresh()
            return
        QApplication.instance().removeEventFilter(self)
        self.reveal_timer.stop()
        self.revealed = False
        self.hide()
        w = getattr(self, "_focus_before", None)
        if w is not None:
            try:
                if w.isVisible():
                    w.setFocus()
            except RuntimeError:           # deleted meanwhile
                pass

    def _refresh(self):
        job = self.current()
        if job is None:
            return
        self.title.setText(job.title)
        if job.cancelled:
            self.message.setText("Stopping…")
        else:
            self.message.setText(job.message or "Please wait…")
        if job.pct is None or job.pct < 0:
            self.bar.setRange(0, 0)          # busy: moving bar
            self.pct.setText("")
        else:
            self.bar.setRange(0, 100)
            self.bar.setValue(job.pct)
            self.pct.setText(f"{job.pct}%")
        self.cancel_btn.setVisible(job.cancellable)
        self.cancel_btn.setEnabled(not job.cancelled)

    def cancel(self):
        job = self.current()
        if job is not None and job.cancellable and not job.cancelled:
            job.cancel()
            self._refresh()

    # ---------------------------------------------------------------- drawing and input
    def paintEvent(self, _):
        if self.revealed:
            p = QPainter(self)
            p.fillRect(self.rect(), QColor(16, 24, 40, 92))     # theme TEXT, dimmed

    def eventFilter(self, obj, e):
        t = e.type()
        if obj is self.parentWidget() and t == QEvent.Resize:
            self.setGeometry(self.parentWidget().rect())
            return False
        if not self.jobs or t not in _BLOCKED or not isinstance(obj, (QWidget, QObject)):
            return False
        w = obj if isinstance(obj, QWidget) else None
        if w is None:
            # a QShortcut (or similar) belonging to the window: block it
            par = obj.parent() if hasattr(obj, "parent") else None
            w = par if isinstance(par, QWidget) else None
            if w is None:
                return False
        if w.window() is not self.window():
            return False                       # another window (a message box): leave it alone
        if w is self.cancel_btn or self.cancel_btn.isAncestorOf(w):
            return False
        if t == QEvent.KeyPress and e.key() == Qt.Key_Escape:
            self.cancel()
            return True
        if t in (QEvent.KeyPress, QEvent.KeyRelease) and w is self.cancel_btn:
            return False
        return True
