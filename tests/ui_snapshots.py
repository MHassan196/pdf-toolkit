"""Build the window off-screen and save a PNG of each screen to tests/snapshots/."""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pdftoolkit.ui import theme  # noqa: E402
from pdftoolkit.ui.main_window import MainWindow  # noqa: E402

out = ROOT / "tests" / "snapshots"
out.mkdir(parents=True, exist_ok=True)

app = QApplication(sys.argv)
app.setStyle("Fusion")
app.setPalette(theme.palette())
app.setFont(QFont("Segoe UI", 10))
app.setStyleSheet(theme.QSS)
win = MainWindow()
win.resize(1280, 820)
win.show()

tmp = Path(tempfile.mkdtemp())
docs = []
for name in ("Invoice_January", "Contract_signed", "Bank_statement"):
    d = pymupdf.open()
    for i in range(3):
        p = d.new_page()
        p.insert_text((60, 90), name.replace("_", " "), fontsize=26)
        p.insert_textbox(pymupdf.Rect(60, 120, 540, 400), "This agreement is made between the Client and the "
                         "Service Provider for the ongoing upkeep of the website. " * 4, fontsize=11)
    f = tmp / f"{name}.pdf"
    d.save(f)
    docs.append(str(f))


def snap(name):
    from PySide6.QtTest import QTest
    QTest.qWait(400)  # let layouts settle and delayed previews render
    win.grab().save(str(out / f"{name}.png"))
    print("saved", name)


snap("01_home")
win.open_tool("merge", docs)
snap("02_merge")
win.open_tool("ocr", [docs[0]])
snap("03_ocr")
win.open_tool("split", [docs[1]])
snap("04_split")
win.open_tool("wm_add", [docs[1]])
win.watermark._render()
snap("05_watermark")
win.open_tool("edit", [docs[1]])
app.processEvents()
ed = win.editor
ed._fit()
# exercise the drag tools the way a mouse would
from PySide6.QtCore import QPointF  # noqa: E402


def drag(tool, a, b):
    ed._set_tool(tool)
    ed._press(QPointF(*a))
    ed._drag(QPointF((a[0] + b[0]) / 2, (a[1] + b[1]) / 2 + 10))
    ed._drag(QPointF(*b))
    ed._release(QPointF(*b))


z = ed.zoom
drag("highlight", (60 * z, 125 * z), (400 * z, 145 * z))
drag("shape", (60 * z, 450 * z), (300 * z, 560 * z))
drag("draw", (320 * z, 460 * z), (520 * z, 540 * z))
drag("whiteout", (60 * z, 300 * z), (540 * z, 330 * z))
annots = [a.type[1] for a in ed._page().annots()]
assert annots == ["Highlight", "Square", "Ink"], annots
assert ed.dirty and len(ed.undo_stack) == 4
ed.undo()
assert len(ed.undo_stack) == 3 and ed.redo_stack
ed.redo()
print("editor tools OK:", annots)
ed._set_tool("edit_text")
snap("06_editor")
# real run through the window: Merge on a background thread, then the result screen
from PySide6.QtTest import QTest  # noqa: E402
mp = win.tool_pages["merge"]
win.stack.setCurrentWidget(mp)
mp._run_or_cancel()
for _ in range(100):
    if win.stack.currentWidget() is win.result:
        break
    QTest.qWait(100)
assert win.stack.currentWidget() is win.result, "merge did not finish"
merged = [p for p in Path(docs[0]).parent.glob("Merged_document*.pdf")]
assert merged and pymupdf.open(merged[0]).page_count == 9
print("merge through UI OK:", merged[0].name)
snap("07_result")
win._nav_to("settings")
snap("08_settings")
win.open_tool("protect", [])
snap("09_protect_empty")
