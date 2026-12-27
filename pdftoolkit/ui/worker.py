"""Run engine jobs on a background thread so the window never freezes.

Every job announces itself on the shared ``hub()``: the main window listens there and covers itself with a
busy overlay (task name, progress, Cancel) until the job ends, so no screen needs its own loading state.
"""
import logging
import traceback

from PySide6.QtCore import QEventLoop, QObject, QRunnable, QThreadPool, Signal

log = logging.getLogger("pdftoolkit")


class Cancelled(Exception):
    pass


class _Signals(QObject):
    progress = Signal(int, str)
    done = Signal(object)
    failed = Signal(str)


class JobHub(QObject):
    """Announces every job's start, progress and end (always on the GUI thread)."""
    started = Signal(object)              # job
    progress = Signal(object, int, str)   # job, percent, message
    finished = Signal(object)             # job


_hub: JobHub | None = None


def hub() -> JobHub:
    global _hub
    if _hub is None:
        _hub = JobHub()
    return _hub


class Job(QRunnable):
    """Calls fn(progress=callback). Emits done(result) or failed(message).

    title: shown on the busy overlay. cancellable: the overlay offers Cancel (the job stops at its next
    progress report). The hub hears about the end before any handler the caller connects, so the overlay is
    gone before a result page or an error message appears."""

    def __init__(self, fn, title: str = "Working", cancellable: bool = True):
        super().__init__()
        self.fn = fn
        self.title = title
        self.cancellable = cancellable
        self.signals = _Signals()
        self.cancelled = False
        self.finished = False
        self.pct = -1                     # -1 = no progress reported yet (the overlay shows a busy bar)
        self.message = ""
        self.setAutoDelete(False)
        # connected first, so they run before the caller's own handlers
        self.signals.progress.connect(self._note_progress)
        self.signals.done.connect(lambda _r: self._end())
        self.signals.failed.connect(lambda _m: self._end())

    def _note_progress(self, pct, msg):
        self.pct = pct
        if msg:
            self.message = msg
        hub().progress.emit(self, pct, msg)

    def _end(self):
        if not self.finished:
            self.finished = True
            hub().finished.emit(self)

    def cancel(self):
        self.cancelled = True

    def _progress(self, pct, msg=""):
        if self.cancelled:
            raise Cancelled()
        self.signals.progress.emit(int(pct), msg)

    def run(self):
        try:
            result = self.fn(progress=self._progress)
        except Cancelled:
            self.signals.failed.emit("")
        except Exception as e:  # noqa: BLE001 - shown to the user
            name = type(e).__name__
            if name == "PdfError":      # a problem the user can fix (wrong password...): no stack trace
                log.info("Job stopped: %s", e)
            else:
                log.error("Job failed:\n%s", traceback.format_exc())
            friendly = str(e) if name in ("PdfError",) or str(e) else name
            self.signals.failed.emit(friendly)
        else:
            self.signals.done.emit(result)

    def start(self):
        hub().started.emit(self)
        QThreadPool.globalInstance().start(self)
        return self


class JobFailed(Exception):
    """run_blocking's job raised (message is what the user should see) or was cancelled (empty message)."""


def run_blocking(fn, title: str = "Working", cancellable: bool = False):
    """Run fn(progress) on a worker thread while the window stays responsive (and shows the busy overlay);
    return its result, or raise JobFailed. For work that callers need to finish before they carry on,
    such as saving before closing."""
    job = Job(fn, title, cancellable)
    loop = QEventLoop()
    box = {}
    job.signals.done.connect(lambda r: (box.setdefault("result", r), loop.quit()))
    job.signals.failed.connect(lambda m: (box.setdefault("error", m), loop.quit()))
    job.start()
    if not job.finished:
        loop.exec()
    if "error" in box:
        raise JobFailed(box["error"])
    return box.get("result")


def word_preview(path: str):
    """The built-in Word engine's pages for a .docx preview, laid out off the GUI thread (it can take a few
    seconds for long documents) behind the busy overlay. None when it can't be shown."""
    from ..core.docx_render import preview_doc
    try:
        return run_blocking(lambda progress: preview_doc(path), "Preparing preview")
    except JobFailed:
        return None
