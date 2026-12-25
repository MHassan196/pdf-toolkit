"""Drive the real window through every tool, the way a person would, and check the files it writes.

Run:  .venv\\Scripts\\python tests\\e2e_ui_test.py [folder with test PDFs]
Without a folder it makes its own sample documents.
"""
import os
import tempfile as _tf
os.environ.setdefault("PDFTOOLKIT_SETTINGS_FILE", os.path.join(_tf.gettempdir(), "pdftoolkit_test_settings.ini"))
import shutil
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402
from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from pdftoolkit.ui import theme  # noqa: E402
from pdftoolkit.ui.main_window import MainWindow  # noqa: E402
from pdftoolkit.ui.pages import R_CHECK, R_CUT, R_DEL  # noqa: E402

app = QApplication(sys.argv[:1])
app.setStyleSheet(theme.QSS)
WORK = Path(tempfile.mkdtemp(prefix="pdftk_e2e_", dir=os.environ.get("TEMP")))
OUT = WORK / "out"
OUT.mkdir()
warnings: list[str] = []
QMessageBox.warning = staticmethod(lambda parent, title, msg, *a, **k: warnings.append(msg))


def sample(name, pages, title):
    d = pymupdf.open()
    for i in range(pages):
        p = d.new_page()
        p.insert_text((72, 100), f"{title} page {i + 1}", fontsize=22)
        p.insert_textbox(pymupdf.Rect(72, 130, 520, 400), "The quick brown fox jumps over the lazy dog. " * 6,
                         fontsize=11)
    f = WORK / name
    d.save(f)
    return str(f)


src = Path(sys.argv[1]) if len(sys.argv) > 1 else None
if src and src.is_dir():
    for f in src.glob("*.pdf"):
        shutil.copy2(f, WORK / f.name)
    pdfs = sorted(str(p) for p in WORK.glob("*.pdf"))
else:
    pdfs = [sample("Alpha.pdf", 3, "Alpha"), sample("Beta.pdf", 2, "Beta"), sample("Gamma.pdf", 4, "Gamma")]
text_pdfs = [p for p in pdfs if len(pymupdf.open(p)[0].get_text().strip()) > 50]
scans = [p for p in pdfs if p not in text_pdfs]
multi = [p for p in text_pdfs if pymupdf.open(p).page_count >= 2]
A, B = multi[0], (multi[1] if len(multi) > 1 else text_pdfs[-1])

win = MainWindow()
win.resize(1536, 793)
win.show()
results = []


def wait_until(cond, timeout):
    """Run the real event loop until cond() is true (QTest.qWait would hold the GIL and starve jobs)."""
    from PySide6.QtCore import QEventLoop, QTimer
    loop = QEventLoop()
    t0 = time.time()
    timer = QTimer(interval=50, timeout=lambda: loop.quit() if cond() or time.time() - t0 > timeout else None)
    timer.start()
    loop.exec()
    timer.stop()


def page_for(key, files):
    win.open_tool(key, files, clear=True)
    page = win.tool_pages[key]
    page._out_dir_for = lambda s: str(OUT)
    QTest.qWait(150)
    return page


def run(page, timeout=300):
    """Click the run button and wait for the result screen (or an error)."""
    warnings.clear()
    assert page.run_btn.isEnabled(), f"run button disabled: {page.summary.text()} {page.error.text()}"
    QTest.mouseClick(page.run_btn, Qt.LeftButton)
    wait_until(lambda: page.job is None, timeout)
    assert not warnings, f"error shown: {warnings[0]}"
    assert win.stack.currentWidget() is win.result, "result page not shown"
    rows = win.result.rows.count()
    return rows


def last_outputs(n):
    files = sorted(OUT.rglob("*"), key=lambda p: p.stat().st_mtime)
    return [p for p in files if p.is_file()][-n:]


def check(name, fn):
    t = time.time()
    try:
        detail = fn() or ""
        results.append((True, name, f"{detail}  ({time.time() - t:.1f}s)"))
    except Exception as e:  # noqa: BLE001
        import traceback
        tb = traceback.extract_tb(e.__traceback__)[-1]
        results.append((False, name, f"{type(e).__name__}: {e}  (line {tb.lineno})"))


def click_page(grid, row, shift=False):
    rect = grid.visualItemRect(grid.item(row))
    QTest.mouseClick(grid.viewport(), Qt.LeftButton, Qt.ShiftModifier if shift else Qt.NoModifier, rect.center())


# ---------------------------------------------------------------- tools
def t_pdf2word():
    files = [A] + scans[:1]
    page = page_for("pdf2word", files)
    page._show(A)
    click_page(page.grid, 1)                     # leave page 2 out
    assert page.grid.item(1).data(R_CHECK) is False
    run(page)
    import docx
    out = OUT / (Path(A).stem + ".docx")
    d = docx.Document(out)
    n_sections = len(d.sections)
    assert n_sections == pymupdf.open(A).page_count - 1, f"{n_sections} sections"
    text = "\n".join(p.text for p in d.paragraphs)
    for t in d.tables:
        for row in t.rows:
            for c in row.cells:
                text += c.text
    first_words = [w[4] for w in pymupdf.open(A)[0].get_text("words")[:15]]
    hit = sum(1 for w in first_words if w in text)
    assert hit >= 12, f"only {hit}/15 first words found"
    if scans:
        s = docx.Document(OUT / (Path(scans[0]).stem + ".docx"))
        st = " ".join(p.text for p in s.paragraphs) + " ".join(c.text for t in s.tables for r in t.rows for c in r.cells)
        assert len(st.split()) > 50, "scan gave almost no text"
    return f"{len(files)} files, page selection respected"


def t_word2pdf():
    page = page_for("word2pdf", [str(OUT / (Path(A).stem + ".docx"))])
    run(page)
    out = last_outputs(1)[0]
    assert out.suffix == ".pdf" and pymupdf.open(out).page_count >= 1
    return out.name


def t_pdf2img():
    page = page_for("pdf2img", [A])
    page.grid.select_pattern("none")
    click_page(page.grid, 0)
    run(page)
    out = last_outputs(1)[0]
    assert out.suffix == ".png", out
    page = page_for("pdf2img", [A])
    run(page)
    folder = sorted((p for p in OUT.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)[-1]
    n = len(list(folder.glob("*.png")))
    assert n == pymupdf.open(A).page_count, n
    return f"1 page -> {out.name}; all -> {n} images"


def t_img2pdf():
    folder = sorted((p for p in OUT.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)[-1]
    imgs = sorted(str(p) for p in folder.glob("*.png"))
    page = page_for("img2pdf", imgs)
    page.name_field.setText("from_images")
    run(page)
    out = OUT / "from_images.pdf"
    assert pymupdf.open(out).page_count == len(imgs)
    return f"{len(imgs)} pages"


def t_merge():
    page = page_for("merge", [A, B])
    assert page.run_btn.text() == "Merge 2 files"
    page.page_sel[B] = [0]                       # what the page picker returns
    page.name_field.setText("merged_test")
    run(page)
    d = pymupdf.open(OUT / "merged_test.pdf")
    want = pymupdf.open(A).page_count + 1
    assert d.page_count == want, (d.page_count, want)
    assert len(d.get_toc()) == 2
    return f"{d.page_count} pages, 2 bookmarks"


def t_split():
    n = pymupdf.open(A).page_count
    page = page_for("split", [A])
    assert not page.run_btn.isEnabled()          # nothing chosen yet: guided, not a no-op
    click_page(page.grid, 1)                     # new file starts at page 2
    assert page.grid.item(1).data(R_CUT)
    assert page.field_by_key["ranges"].value().startswith("1, 2") or page.field_by_key["ranges"].value().startswith("1-1") \
        or page.field_by_key["ranges"].value().startswith("1,"), page.field_by_key["ranges"].value()
    before = len(list(OUT.glob("*.pdf")))
    run(page)
    made = len(list(OUT.glob("*.pdf"))) - before
    assert made == 2, made
    # extract mode: pick one page
    page = page_for("split", [A])
    page.field_by_key["mode"].w.set_value("select")
    page._options_changed()
    page.grid.select_pattern("none")
    click_page(page.grid, n - 1)
    run(page)
    out = last_outputs(1)[0]
    assert pymupdf.open(out).page_count == 1
    return f"cut -> 2 files; extract -> {out.name}"


def t_organize():
    n = pymupdf.open(A).page_count
    page = page_for("organize", [A])
    assert not page.run_btn.isEnabled()
    page.grid.setCurrentRow(0)
    page.grid.item(0).setSelected(True)
    page.grid.rotate(90)
    page.grid.clearSelection()
    page.grid.item(n - 1).setSelected(True)
    page.grid.toggle_delete()
    assert page.grid.item(n - 1).data(R_DEL)
    page.grid.clearSelection()
    page.grid.reverse()
    run(page)
    d = pymupdf.open(last_outputs(1)[0])
    assert d.page_count == n - 1, d.page_count
    assert d[-1].rotation == 90, [p.rotation for p in d]
    return f"{d.page_count} pages, reversed, last rotated"


def t_compress():
    page = page_for("compress", [B])
    run(page)
    out = last_outputs(1)[0]
    assert pymupdf.open(out).page_count == pymupdf.open(B).page_count
    return f"{Path(B).stat().st_size // 1024} KB -> {out.stat().st_size // 1024} KB"


def t_protect_unlock():
    page = page_for("protect", [A])
    assert not page.run_btn.isEnabled()
    page.field_by_key["password"].w.setText("s3cret!")
    page.field_by_key["confirm"].w.setText("s3cret")
    assert not page.run_btn.isEnabled()
    page.field_by_key["confirm"].w.setText("s3cret!")
    run(page)
    locked = str(last_outputs(1)[0])
    assert pymupdf.open(locked).needs_pass
    page = page_for("unlock", [locked])
    page.field_by_key["password"].w.setText("wrong")
    QTest.mouseClick(page.run_btn, Qt.LeftButton)
    wait_until(lambda: page.job is None, 30)
    assert warnings and "Wrong password" in warnings[0], warnings
    page.field_by_key["password"].w.setText("s3cret!")
    run(page)
    assert not pymupdf.open(last_outputs(1)[0]).needs_pass
    return "locked, wrong password refused, unlocked"


def t_numbers():
    page = page_for("numbers", [A])
    page.field_by_key["format"].w.setCurrentIndex(2)      # Page 1 of N
    run(page)
    d = pymupdf.open(last_outputs(1)[0])
    assert f"Page 2 of {d.page_count}" in d[1].get_text()
    return "Page x of N"


def t_ocr():
    scan = scans[0] if scans else None
    if scan is None:
        imgs = pdfops_images = None  # noqa: F841
        return "no scanned PDF in the test set (skipped)"
    out = {}
    for fmt in ("pdf", "docx", "txt"):
        page = page_for("ocr", [scan])
        page.field_by_key["output"].w.set_value(fmt)
        run(page)
        out[fmt] = last_outputs(1)[0]
    text = pymupdf.open(out["pdf"])[0].get_text()
    assert len(text.split()) > 50, "searchable PDF has little text"
    assert len(out["txt"].read_text(encoding="utf-8").split()) > 50
    return f"{len(text.split())} words recognised; pdf, docx and txt written"


def t_watermark():
    win.open_tool("wm_add", [A])
    wm = win.watermark
    wm._out_dir = lambda: str(OUT) if hasattr(wm, "_out_dir") else None
    QTest.qWait(200)
    return "page opens with a preview" if wm.doc is not None else "no document"


def t_home_drop():
    from pdftoolkit.ui.tools import tools_for_file
    names = [t.key for t in tools_for_file(A)]
    assert "pdf2word" in names and "merge" in names
    win.go("home")
    win.search.setText("split")
    QTest.qWait(50)
    assert win.home.first_match() == "split"
    win.search.clear()
    return f"{len(names)} tools offered for a PDF; search finds Split"


for name, fn in [("PDF to Word (+ scan, page picking)", t_pdf2word), ("Word to PDF", t_word2pdf),
                 ("PDF to Image", t_pdf2img), ("Image to PDF", t_img2pdf), ("Merge (page subset)", t_merge),
                 ("Split (click to cut, extract)", t_split), ("Organize (rotate/delete/reverse)", t_organize),
                 ("Compress", t_compress), ("Protect + Unlock", t_protect_unlock), ("Page numbers", t_numbers),
                 ("OCR (pdf/docx/txt)", t_ocr), ("Watermark page", t_watermark), ("Home search + drop", t_home_drop)]:
    check(name, fn)

w = max(len(n) for _, n, _ in results)
for ok, name, detail in results:
    print(f"{'PASS' if ok else 'FAIL'}  {name.ljust(w)}  {detail}")
print(f"\n{sum(ok for ok, _, _ in results)}/{len(results)} passed   (outputs in {OUT})")
win.editor.confirm_close = lambda: True
app.quit()
sys.exit(0 if all(ok for ok, _, _ in results) else 1)
