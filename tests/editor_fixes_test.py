"""Checks for the editor and app-wide fixes: text formatting kept and applied, editing text in place,
signatures on several pages, closing the file, the busy overlay, and OCR of photos.

Run:  .venv\\Scripts\\python tests\\editor_fixes_test.py [--snaps]
--snaps saves pictures of the changed screens (125% scaling, 1536x793) to .cache/snaps.
"""
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("PDFTOOLKIT_SETTINGS_FILE", os.path.join(tempfile.gettempdir(), "pdftoolkit_test_settings.ini"))
SNAPS = "--snaps" in sys.argv
if SNAPS:
    os.environ["QT_SCALE_FACTOR"] = "1.25"
else:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from pdftoolkit.ui import theme  # noqa: E402
from pdftoolkit.ui.editor import Floating, TextStyle  # noqa: E402
from pdftoolkit.ui.main_window import MainWindow  # noqa: E402
from pdftoolkit.ui.worker import Job  # noqa: E402

app = QApplication(sys.argv[:1])
theme.setup(app)
WORK = Path(tempfile.mkdtemp(prefix="pdftk_fix_", dir=os.environ.get("TEMP")))
SNAP_DIR = ROOT / ".cache" / "snaps"
POPPINS_BOLD = str(ROOT / "assets" / "fonts" / "Poppins-Bold.ttf")
answers = {"question": QMessageBox.Discard}
QMessageBox.question = staticmethod(lambda *a, **k: answers["question"])
QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)

win = MainWindow()
win.resize(1536, 793)
win.show()
ed = win.editor
results = []


def snap(name):
    if SNAPS:
        QTest.qWait(400)
        win.grab().save(str(SNAP_DIR / f"{name}.png"))


def make_pdf(pages=3, subset=True) -> str:
    d = pymupdf.open()
    for i in range(pages):
        p = d.new_page()
        p.insert_text((72, 90), f"Bold heading {i + 1}", fontsize=18, fontname="hebo", color=(0.82, 0.23, 0.2))
        p.insert_text((72, 130), "Plain body text here", fontsize=11, fontname="tiro")
        p.insert_text((72, 170), "Poppins line", fontsize=14, fontname="PopB", fontfile=POPPINS_BOLD)
        p.insert_text((72, 210), "Italic words", fontsize=12, fontname="heit")
    if subset:
        d.subset_fonts()
    f = WORK / f"doc{time.time_ns()}.pdf"
    d.save(f)
    return str(f)


def check(name, fn):
    try:
        detail = fn()
        results.append((True, name, detail or ""))
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        results.append((False, name, f"{type(e).__name__}: {e}"))


def view_pt(x, y):
    v = ed._to_view(pymupdf.Rect(x, y, x, y))
    return QPoint(int(v.left()), int(v.top()))


def span_with(text):
    for b in ed._page().get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            for sp in ln["spans"]:
                if text in sp["text"]:
                    return sp
    return None


def open_editor(path):
    win.open_tool("edit", [path])
    ed.set_tool("edit_text")
    QTest.qWait(150)


def click_span(text):
    sp = span_with(text)
    assert sp, f"no span with {text!r}"
    r = pymupdf.Rect(sp["bbox"])
    QTest.mouseClick(ed.canvas, Qt.LeftButton, Qt.NoModifier, view_pt(r.x0 + 4, (r.y0 + r.y1) / 2))
    QTest.qWait(50)
    assert ed.inline is not None, "clicking text should open the inline editor"
    return sp


def type_over(text):
    ed.inline.selectAll()
    QTest.keyClicks(ed.inline, text)


# ------------------------------------------------------------------ 1 + 3: formatting kept, edited in place
def t_bold_kept():
    open_editor(make_pdf())
    before = click_span("Bold heading 1")
    assert ed.inline.isVisible() and ed.inline.parent() is ed.canvas, "editor should sit on the page"
    assert ed.inline.font().bold(), "the inline editor should show the text bold"
    assert ed.bold.isChecked(), "Bold should be on for bold text"
    type_over("Changed heading")
    snap("20_editor_inline")
    QTest.keyClick(ed.inline, Qt.Key_Return)
    QTest.qWait(50)
    sp = span_with("Changed heading")
    assert sp, "edited text missing"
    assert "Bold" in sp["font"], f"bold lost: {sp['font']}"
    assert abs(sp["size"] - before["size"]) < 0.1, (sp["size"], before["size"])
    assert sp["color"] == before["color"], (hex(sp["color"]), hex(before["color"]))
    assert not span_with("Bold heading 1"), "old text should be gone"
    return f"{before['font']} -> {sp['font']}, size {sp['size']:.0f}, colour kept"


def t_embedded_font_kept():
    # a subset font (no character map left): the matching bundled family, still bold
    before = click_span("Poppins line")
    assert ed.font_box.currentData() == "Poppins" and ed.bold.isChecked(), ed.font_box.currentText()
    type_over("Poppins subset")
    QTest.keyClick(ed.inline, Qt.Key_Return)
    sp0 = span_with("Poppins subset")
    assert sp0 and "Poppins" in sp0["font"] and "Bold" in sp0["font"], sp0 and sp0["font"]
    # a fully embedded font is reused as it is
    ed.close_file(ask=False)
    open_editor(make_pdf(1, subset=False))
    before = click_span("Poppins line")
    assert ed.font_box.currentText().endswith("(original)"), ed.font_box.currentText()
    type_over("Poppins edited")
    QTest.keyClick(ed.inline, Qt.Key_Return)
    sp = span_with("Poppins edited")
    assert sp and "Poppins" in sp["font"], sp and sp["font"]
    assert ed.font_box.findData("__original__") < 0, "the (original) choice should go when editing ends"
    return f"subset: {sp0['font']}; full: {before['font']} -> {sp['font']} (reused)"


def t_italic_kept():
    click_span("Italic words")
    assert ed.italic.isChecked()
    type_over("Still italic")
    QTest.keyClick(ed.inline, Qt.Key_Enter)
    sp = span_with("Still italic")
    assert "Oblique" in sp["font"] or "Italic" in sp["font"], sp["font"]
    return sp["font"]


def t_panel_applies_to_edit():
    click_span("Plain body text")
    ed.font_box.setCurrentIndex(ed.font_box.findData("Courier"))
    QTest.mouseClick(ed.bold, Qt.LeftButton)
    QTest.mouseClick(ed.italic, Qt.LeftButton)
    ed.size_box.setValue(16)
    QTest.mouseClick(ed.swatches["#2F6FDB"], Qt.LeftButton)
    assert ed.inline is not None, "using the panel must not end the edit"
    assert ed.inline.font().bold() and ed.inline.font().italic()
    ed.inline.setFocus()
    type_over("Formatted")
    QTest.keyClick(ed.inline, Qt.Key_Return)
    sp = span_with("Formatted")
    assert sp["font"] == "Courier-BoldOblique", sp["font"]
    assert abs(sp["size"] - 16) < 0.1, sp["size"]
    assert sp["color"] == 0x2F6FDB, hex(sp["color"])
    return f"{sp['font']} {sp['size']:.0f}pt #{sp['color']:06X}"


def t_escape_and_click_outside():
    sp = click_span("Bold heading")
    type_over("Should not stay")
    QTest.keyClick(ed.inline, Qt.Key_Escape)
    assert ed.inline is None and span_with("Bold heading") and not span_with("Should not stay")
    click_span("Bold heading")
    type_over("Kept by click")
    QTest.mouseClick(ed.canvas, Qt.LeftButton, Qt.NoModifier, view_pt(400, 700))   # empty part of the page
    QTest.qWait(50)
    assert ed.inline is None and span_with("Kept by click"), "a click outside should keep the change"
    ed.undo()
    assert span_with("Bold heading") and not span_with("Kept by click"), "undo should bring the old text back"
    return "Esc cancels, click outside commits, Ctrl+Z undoes"


def t_new_text_box():
    ed.set_tool("add_text")
    ed.font_box.setCurrentIndex(ed.font_box.findData("Times"))
    if not ed.bold.isChecked():
        QTest.mouseClick(ed.bold, Qt.LeftButton)
    ed.size_box.setValue(20)
    QTest.mouseClick(ed.canvas, Qt.LeftButton, Qt.NoModifier, view_pt(100, 400))
    assert ed.inline is not None
    QTest.keyClicks(ed.inline, "Brand new")
    QTest.keyClick(ed.inline, Qt.Key_Return)
    assert ed.float is not None and ed.float.kind == "text"
    QTest.mouseClick(ed.italic, Qt.LeftButton)          # format still applies while it's being placed
    assert ed.float.style.italic
    ed._place()
    sp = span_with("Brand new")
    assert sp["font"] == "Times-BoldItalic" and abs(sp["size"] - 20) < 0.5, (sp["font"], sp["size"])
    ed.font_box.setCurrentIndex(ed.font_box.findData("Poppins"))
    QTest.mouseClick(ed.canvas, Qt.LeftButton, Qt.NoModifier, view_pt(100, 500))
    QTest.keyClicks(ed.inline, "Poppins new")
    QTest.keyClick(ed.inline, Qt.Key_Return)
    ed._place()
    sp2 = span_with("Poppins new")
    assert "Poppins" in sp2["font"], sp2["font"]
    return f"{sp['font']} {sp['size']:.0f}pt; {sp2['font']}"


def t_rest_of_line_moves():
    d = pymupdf.open()
    p = d.new_page()
    w = pymupdf.get_text_length("Name: ", "hebo", 12)
    p.insert_text((72, 100), "Name: ", fontsize=12, fontname="hebo")
    p.insert_text((72 + w, 100), "Ada Lovelace", fontsize=12, fontname="helv")
    p.insert_text((400, 100), "Column", fontsize=12, fontname="helv")
    f = WORK / "line.pdf"
    d.save(f)
    open_editor(str(f))
    old = span_with("Ada Lovelace")
    click_span("Name:")
    type_over("Full name: ")
    QTest.keyClick(ed.inline, Qt.Key_Return)
    new = span_with("Ada Lovelace")
    grow = pymupdf.get_text_length("Full name: ", "hebo", 12) - w
    assert abs((new["bbox"][0] - old["bbox"][0]) - grow) < 1.5, (old["bbox"], new["bbox"], grow)
    assert new["font"] == "Helvetica", new["font"]
    assert "overlaps" not in ed.hint.text()
    click_span("Full name:")
    type_over("A much much longer label that runs far to the right: ")
    QTest.keyClick(ed.inline, Qt.Key_Return)
    assert "overlaps" in ed.hint.text(), ed.hint.text()
    ed.close_file(ask=False)
    return f"following text moved {grow:.1f}pt and kept Helvetica; clash with a column is reported"


def t_unnamed_bold_font():
    """Fonts with no name (Type 3, e.g. from Google Docs): bold is read from how dark the text is."""
    cv = ROOT / "test-docs" / "MuhammadHassanCV.pdf"
    if not cv.exists():
        return "skipped (test-docs CV not present)"
    open_editor(str(cv))
    sp = click_span("Frontend Developer")
    assert ed.bold.isChecked(), "bold Type 3 text should be recognised as bold"
    type_over("Frontend Engineer")
    QTest.keyClick(ed.inline, Qt.Key_Return)
    new = span_with("Frontend Engineer")
    assert new and "Bold" in new["font"], new and new["font"]
    click_span("Developed and coded")
    assert not ed.bold.isChecked(), "regular Type 3 text should not be bold"
    QTest.keyClick(ed.inline, Qt.Key_Escape)
    ed.close_file(ask=False)
    return f"{sp['font']} -> {new['font']}; body text stays regular"


# ------------------------------------------------------------------ 2: signature on several pages
def sig_png():
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 90, 30), False)
    pix.clear_with(20)
    return pix.tobytes("png")


def images_by_page():
    return [[tuple(round(v) for v in i["bbox"]) for i in ed.doc[k].get_image_info()] for k in range(ed.doc.page_count)]


def t_sign_pages():
    open_editor(make_pdf(4))
    ed.set_tool("sign")
    assert ed.sign_section.isVisible()
    ed.sign_scope._buttons["pages"].click()
    ed.sign_pages.setText("1, 3-4")
    ed._start_float(Floating("image", pymupdf.Rect(300, 600, 460, 650), data=sig_png(), signature=True))
    snap("21_editor_sign_pages")
    QTest.keyClick(ed.canvas, Qt.Key_Return)
    imgs = images_by_page()
    assert [len(x) for x in imgs] == [1, 0, 1, 1], imgs
    assert imgs[0] == imgs[2] == imgs[3], imgs
    ed.undo()
    assert [len(x) for x in images_by_page()] == [0, 0, 0, 0], "one undo removes the signature from every page"
    ed.sign_scope._buttons["all"].click()
    ed._start_float(Floating("image", pymupdf.Rect(300, 600, 460, 650), data=sig_png(), signature=True))
    ed._place()
    assert [len(x) for x in images_by_page()] == [1, 1, 1, 1]
    ed.sign_scope._buttons["pages"].click()
    ed.sign_pages.setText("9")
    assert "outside" in ed.sign_note.text(), ed.sign_note.text()
    return f"pages 1,3,4 at {imgs[0][0]}; all pages; bad range flagged"


# ------------------------------------------------------------------ 6: closing the file
def t_close_file():
    open_editor(make_pdf(1))
    ed._snapshot()                         # an unsaved change
    assert ed.close_btn.isVisible() and ed.close_btn.isEnabled()
    answers["question"] = QMessageBox.Cancel
    assert not ed.close_file() and ed.doc is not None, "Cancel keeps the file open"
    answers["question"] = QMessageBox.Discard
    QTest.mouseClick(ed.close_btn, Qt.LeftButton)
    assert ed.doc is None and ed.body.currentIndex() == 0 and ed.thumbs.count() == 0
    assert not ed.close_btn.isEnabled()
    # leaving with Back (discarding) and coming back starts empty too
    open_editor(make_pdf(1))
    ed._snapshot()
    ed.back.emit()
    assert win.stack.currentWidget() is win.home
    win.open_tool("edit", [])
    assert ed.doc is None and ed.body.currentIndex() == 0, "Edit PDF should open empty after discarding"
    snap("22_editor_after_close")
    # leaving with no changes also clears it
    open_editor(make_pdf(1))
    win.go("recent")
    win.open_tool("edit", [])
    assert ed.doc is None and ed.body.currentIndex() == 0
    return "Close file asks, then shows the drop screen; Back + reopen is empty"


# ------------------------------------------------------------------ 5: the busy overlay
def t_busy_overlay():
    win.go("home")

    def slow(progress):
        for i in range(60):
            progress(i * 100 // 60, f"Step {i + 1} of 60")
            time.sleep(0.05)
        return "done"

    got = []
    job = Job(slow, "Compress PDF")
    job.signals.done.connect(got.append)
    job.signals.failed.connect(lambda m: got.append(("failed", m)))
    job.start()
    QTest.qWait(600)
    ov = win.busy
    assert ov.isVisible() and ov.card.isVisible(), "overlay should show for a running job"
    assert ov.title.text() == "Compress PDF" and "%" in ov.pct.text(), (ov.title.text(), ov.pct.text())
    snap("23_busy_overlay")
    # nothing behind it reacts
    QTest.mouseClick(win.nav["recent"], Qt.LeftButton)
    QTest.keyClick(win, Qt.Key_K, Qt.ControlModifier)
    QTest.keyClicks(win.search, "split")
    assert win.stack.currentWidget() is win.home, "sidebar should be blocked"
    assert win.search.text() == "", "search should be blocked"
    QTest.mouseClick(ov.cancel_btn, Qt.LeftButton)
    for _ in range(40):
        if got:
            break
        QTest.qWait(50)
    QTest.qWait(50)
    assert got and got[0] == ("failed", ""), got
    assert not ov.isVisible(), "overlay should go when the job ends"
    QTest.mouseClick(win.nav["recent"], Qt.LeftButton)
    assert win.stack.currentWidget() is win.recent, "navigation works again"
    # a short job blocks input at once but doesn't flash the card
    quick = Job(lambda progress: 1, "Quick")
    quick.start()
    assert ov.isVisible() and not ov.card.isVisible() and not ov.revealed
    for _ in range(40):
        if quick.finished:
            break
        QTest.qWait(25)
    assert quick.finished and not ov.isVisible()
    return "shows title + progress, blocks sidebar/search/Ctrl+K, Cancel stops it, hides after"


# ------------------------------------------------------------------ 4: OCR of a phone photo
def t_ocr_photo():
    photo = ROOT / "test-docs" / "sample.jpeg"
    if not photo.exists():
        return "skipped (test-docs/sample.jpeg not present)"
    from pdftoolkit.core import ocr
    out = WORK / "ocr"
    out.mkdir()
    pdf = ocr.run_ocr([str(photo)], lambda f: str(out), ["eng"], "pdf")[0][0]
    d = pymupdf.open(pdf)
    words = d[0].get_text().split()
    assert len(words) > 250, len(words)
    assert d[0].search_for("Optical Character Recognition"), "phrase not searchable"
    txt = ocr.run_ocr([str(photo)], lambda f: str(out), ["eng"], "txt")[0][0]
    assert "data integrity" in Path(txt).read_text(encoding="utf-8")
    return f"{len(words)} searchable words"


for name, fn in [("Edit keeps bold, size, colour (in place)", t_bold_kept),
                 ("Edit reuses the embedded font", t_embedded_font_kept),
                 ("Edit keeps italic", t_italic_kept),
                 ("Font/size/B/I/colour apply to edited text", t_panel_applies_to_edit),
                 ("Esc / click outside / undo", t_escape_and_click_outside),
                 ("New text box uses the format", t_new_text_box),
                 ("Rest of the line moves with longer text", t_rest_of_line_moves),
                 ("Bold kept for unnamed (Type 3) fonts", t_unnamed_bold_font),
                 ("Signature on chosen / all pages", t_sign_pages),
                 ("Close file and leaving reset the editor", t_close_file),
                 ("Busy overlay blocks and cancels", t_busy_overlay),
                 ("OCR of a phone photo", t_ocr_photo)]:
    check(name, fn)

w = max(len(n) for _, n, _ in results)
for ok, name, detail in results:
    print(f"{'PASS' if ok else 'FAIL'}  {name.ljust(w)}  {detail}")
print(f"\n{sum(ok for ok, _, _ in results)}/{len(results)} passed")
ed.confirm_close = lambda: True
app.quit()
sys.exit(0 if all(ok for ok, _, _ in results) else 1)
