"""Run engine jobs on a background thread so the window never freezes."""
import logging
import traceback

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

log = logging.getLogger("pdftoolkit")


class Cancelled(Exception):
    pass


class _Signals(QObject):
    progress = Signal(int, str)
    done = Signal(object)
    failed = Signal(str)


class Job(QRunnable):
    """Calls fn(progress=callback). Emits done(result) or failed(message)."""

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.signals = _Signals()
        self.cancelled = False
        self.setAutoDelete(False)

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
        QThreadPool.globalInstance().start(self)
        return self
