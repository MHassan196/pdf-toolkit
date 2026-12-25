"""Quick end-to-end check of the PDF engine. Run:  .venv\\Scripts\\python tests\\smoke_test.py"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pymupdf  # noqa: E402

from pdftoolkit.core import convert, ocr, pdfops, watermark  # noqa: E402
from pdftoolkit.paths import find_soffice  # noqa: E402

results = []


def check(name, fn):
    try:
        detail = fn()
        results.append((True, name, detail or ""))
    except Exception as e:  # noqa: BLE001
        import traceback
        line = traceback.extract_tb(e.__traceback__)[-1]
        results.append((False, name, f"{type(e).__name__}: {e}  (line {line.lineno}: {line.line})"))


def make_pdf(path, pages=3, label="Doc"):
    doc = pymupdf.open()
    for i in range(pages):
        p = doc.new_page()
        p.insert_text((72, 100), f"{label} page {i + 1}", fontsize=24)
        p.insert_text((72, 140), "The quick brown fox jumps over the lazy dog.", fontsize=12)
    doc.save(path)
    return path


with tempfile.TemporaryDirectory() as t:
    T = Path(t)
    a = make_pdf(str(T / "a.pdf"), 3, "Alpha")
    b = make_pdf(str(T / "b.pdf"), 2, "Beta")

    def t_merge():
        out = pdfops.merge([a, b], str(T / "m.pdf"))
        d = pymupdf.open(out)
        assert d.page_count == 5 and len(d.get_toc()) == 2
        return f"{d.page_count} pages"
    check("merge", t_merge)

    def t_split():
        outs = pdfops.split(a, str(T), "ranges", "1-2, 3")
        assert len(outs) == 2 and pymupdf.open(outs[0]).page_count == 2
        outs = pdfops.split(a, str(T), "every")
        assert len(outs) == 3
        return f"{len(outs)} parts"
    check("split", t_split)

    check("compress", lambda: "%s -> %s bytes" % pdfops.compress(a, str(T / "c.pdf"))[1:])

    def t_org():
        out = pdfops.organize(a, str(T / "o.pdf"), "1", 90, "3")
        d = pymupdf.open(out)
        assert d.page_count == 2 and d[0].rotation == 90
    check("organize", t_org)

    def t_protect():
        out = pdfops.protect(a, str(T / "p.pdf"), "secret")
        assert pymupdf.open(out).needs_pass
        out2 = pdfops.unlock(out, str(T / "u.pdf"), "secret")
        assert not pymupdf.open(out2).needs_pass
        try:
            pdfops.unlock(out, str(T / "u2.pdf"), "wrong")
            raise AssertionError("wrong password accepted")
        except pdfops.PdfError:
            pass
    check("protect + unlock", t_protect)

    def t_numbers():
        out = pdfops.page_numbers(a, str(T / "n.pdf"), "bottom-center", "page_n_of")
        assert "Page 2 of 3" in pymupdf.open(out)[1].get_text()
    check("page numbers", t_numbers)

    def t_images():
        imgs = pdfops.pdf_to_images(a, str(T), "png", 72)
        out = pdfops.images_to_pdf(imgs, str(T / "i.pdf"), "a4", "small")
        assert pymupdf.open(out).page_count == 3
        return f"{len(imgs)} images"
    check("pdf <-> images", t_images)

    def t_watermark():
        d = pymupdf.open(a)
        watermark.apply_text(d, "CONFIDENTIAL", 48, 0.3, -40)
        d.save(str(T / "w.pdf"))
        d = pymupdf.open(str(T / "w.pdf"))
        assert "CONFIDENTIAL" in d[0].get_text()
        counts = watermark.remove(d)
        assert counts["marked"] == 3, counts
        assert "CONFIDENTIAL" not in d[0].get_text() and "Alpha page 1" in d[0].get_text()
        return str(counts)
    check("watermark add + remove", t_watermark)

    def t_word():
        out, note = convert.pdf_to_word(a, str(T / "a.docx"))
        assert Path(out).stat().st_size > 1000
    check("pdf -> word", t_word)

    def t_ocr():
        imgs = pdfops.pdf_to_images(a, str(T / "ocrsrc"), "png", 200)
        scan = pdfops.images_to_pdf(imgs[:1], str(T / "scan.pdf"))
        (path, note), = ocr.run_ocr([scan], lambda f: str(T), ["eng"], "pdf")
        text = pymupdf.open(path)[0].get_text()
        assert "quick brown fox" in text.lower(), text
        (docx_path, _), = ocr.run_ocr([scan], lambda f: str(T), ["eng"], "docx")
        assert Path(docx_path).stat().st_size > 1000
        # a page scanned sideways: should be turned upright and read
        from PIL import Image
        Image.open(imgs[1]).rotate(90, expand=True).save(T / "side.png")
        side = pdfops.images_to_pdf([str(T / "side.png")], str(T / "side.pdf"))
        (p2, note2), = ocr.run_ocr([side], lambda f: str(T), ["eng"], "pdf")
        pg = pymupdf.open(p2)[0]
        t2 = pg.get_text().lower()
        assert "quick brown fox" in t2, t2
        # the invisible text must sit over the visible words (so search highlights land right)
        hits = pg.search_for("quick")
        assert hits and pg.rect.contains(hits[0]), hits
        return f"sideways page: {note2 or 'not turned'}"
    check("ocr", t_ocr)

    def t_office():
        so = find_soffice()
        if not so:
            return "SKIPPED (LibreOffice not found)"
        src = T / "note.txt"
        src.write_text("Hello from Word to PDF")
        out = convert.office_to_pdf(str(src), str(T), so)
        assert "Hello" in pymupdf.open(out)[0].get_text()
    check("office -> pdf", t_office)

for ok, name, detail in results:
    print(("PASS" if ok else "FAIL"), name, "-", detail)
sys.exit(0 if all(r[0] for r in results) else 1)
