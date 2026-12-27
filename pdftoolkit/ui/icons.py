"""Line icons drawn from SVG path data, tinted to any colour."""
from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

PATHS = {
    "home": "M3 11l9-8 9 8 M5 10v10h14V10",
    "convert": "M7 7h13l-3-3 M17 17H4l3 3",
    "organize": "M4 4h7v7H4z M13 4h7v7h-7z M4 13h7v7H4z M13 13h7v7h-7z",
    "edit": "M12 20h9 M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z",
    "drop": "M12 2.7l5.7 5.7a8 8 0 1 1-11.3 0z",
    "drop-off": "M12 2.7l5.7 5.7a8 8 0 0 1 1.6 9 M6.3 8.4a8 8 0 0 0 11.1 11.5 M3 3l18 18",
    "shield": "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z",
    "scan": "M3 7V5a2 2 0 0 1 2-2h2 M17 3h2a2 2 0 0 1 2 2v2 M21 17v2a2 2 0 0 1-2 2h-2 M7 21H5a2 2 0 0 1-2-2v-2 M7 9h10 M7 12h10 M7 15h6",
    "clock": "M12 7v5l3 2 M21 12a9 9 0 1 1-9-9 9 9 0 0 1 9 9z",
    "settings": "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z M12 2v3 M12 19v3 M4.9 4.9l2.1 2.1 M17 17l2.1 2.1 M2 12h3 M19 12h3 M4.9 19.1 7 17 M17 7l2.1-2.1",
    "file": "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z M14 3v5h5",
    "file-text": "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z M14 3v5h5 M9 13h6 M9 17h6",
    "file-down": "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z M14 3v5h5 M12 18v-6 M9 15l3 3 3-3",
    "file-plus": "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z M12 11v6 M9 14h6",
    "image": "M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z M9 10a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3z M21 15l-5-5L5 21",
    "images": "M3 5h18v14H3z M3 15l5-5 4 4 3-3 6 6 M15 9h.01",
    "layers": "M12 3 3 8l9 5 9-5-9-5z M3 16l9 5 9-5 M3 12l9 5 9-5",
    "scissors": "M6 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M20 4 8.1 15.9 M14.5 14.5 20 20 M8.1 8.1 12 12",
    "compress": "M4 14h6v6 M20 10h-6V4 M14 10l7-7 M3 21l7-7",
    "rotate": "M21 12a9 9 0 1 1-3-6.7L21 8 M21 3v5h-5",
    "rotate-left": "M3 12a9 9 0 1 0 3-6.7L3 8 M3 3v5h5",
    "reverse": "M7 4v16 M4 7l3-3 3 3 M17 20V4 M14 17l3 3 3-3",
    "pages": "M8 3h11v15H8z M5 6v15h11",
    "sign": "M3 17c3-3 5-8 7-8s-1 8 2 8 3-4 5-4 2 3 4 3 M3 21h18",
    "lock": "M5 11h14v10H5z M8 11V7a4 4 0 0 1 8 0v4",
    "unlock": "M5 11h14v10H5z M8 11V7a4 4 0 0 1 7.9-1",
    "hash": "M4 9h16 M4 15h16 M10 3 8 21 M16 3l-2 18",
    "upload": "M12 16V4 M7 9l5-5 5 5 M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3",
    "search": "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14z M20 20l-3.5-3.5",
    "plus": "M12 5v14 M5 12h14",
    "x": "M6 6l12 12 M18 6 6 18",
    "check": "M5 12l5 5 9-10",
    "back": "M15 6l-6 6 6 6",
    "next": "M9 6l6 6-6 6",
    "folder": "M3 6a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
    "undo": "M9 14 4 9l5-5 M4 9h11a5 5 0 0 1 0 10h-3",
    "redo": "M15 14l5-5-5-5 M20 9H9a5 5 0 0 0 0 10h3",
    "cursor": "M5 3l14 8-6 2-2 6z",
    "text-cursor": "M5 5h14 M12 5v14 M9 19h6",
    "text-plus": "M4 7V5h16v2 M12 5v14 M9 19h6 M19 15v6 M16 18h6",
    "pen": "M3 17c3-3 5-8 7-8s-1 8 2 8 3-4 5-4 2 3 4 3",
    "highlight": "M9 11l-6 6v3h3l6-6 M14 4l6 6-8 8-6-6z",
    "square": "M4 4h16v16H4z",
    "eraser": "M20 20H8l-4-4 10-10 7 7-6 7 M6 14l5 5",
    "trash": "M3 6h18 M8 6V4h8v2 M6 6l1 14h10l1-14",
    "download": "M12 3v12 M7 10l5 5 5-5 M5 21h14",
    "minus": "M5 12h14",
    "sort": "M4 6h10 M4 12h7 M4 18h4 M17 4v16 M14 17l3 3 3-3",
    "open": "M14 4h6v6 M20 4l-9 9 M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5",
}


@lru_cache(maxsize=512)
def pixmap(name: str, color: str = "#475467", size: int = 20, stroke: float = 1.7) -> QPixmap:
    d = PATHS.get(name, PATHS["file"])
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round"><path d="{d}"/></svg>')
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    scale = 2
    pm = QPixmap(size * scale, size * scale)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    renderer.render(p, QRectF(0, 0, size * scale, size * scale))
    p.end()
    pm.setDevicePixelRatio(scale)
    return pm


def icon(name: str, color: str = "#475467", size: int = 20, active: str | None = None) -> QIcon:
    ic = QIcon(pixmap(name, color, size))
    if active:
        ic.addPixmap(pixmap(name, active, size), QIcon.Normal, QIcon.On)
    return ic
