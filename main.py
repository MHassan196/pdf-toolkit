"""PDF Toolkit — start the desktop app."""
import logging
import multiprocessing
import sys


def selftest(out_dir: str) -> int:
    """Hidden check for the packaged app: `PDF Toolkit.exe --selftest <folder>` writes selftest.txt there."""
    from pathlib import Path

    import pymupdf

    from pdftoolkit.core import convert, ocr, pdfops, watermark
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    lines, ok = [], True

    def step(name, fn):
        nonlocal ok
        try:
            lines.append(f"PASS {name} {fn() or ''}")
        except Exception as e:  # noqa: BLE001
            ok = False
            lines.append(f"FAIL {name} {type(e).__name__}: {e}")

    src = pymupdf.open()
    for i in range(2):
        src.new_page().insert_text((72, 100), f"The quick brown fox page {i + 1}", fontsize=20)
    a = str(out / "a.pdf")
    src.save(a)
    step("merge", lambda: pdfops.merge([a, a], str(out / "m.pdf")))
    step("pdf->word", lambda: convert.pdf_to_word(a, str(out / "a.docx"))[0])

    def wm():
        d = pymupdf.open(a)
        watermark.apply_text(d, "DRAFT", size=40)
        counts = watermark.remove(d)
        assert counts["marked"] == 2 and "DRAFT" not in d[0].get_text(), counts
        return counts
    step("watermark", wm)

    def ocr_test():
        pix = pymupdf.open(a)[0].get_pixmap(dpi=150)
        scan = pymupdf.open()
        p = scan.new_page()
        p.insert_image(p.rect, pixmap=pix)
        scan.save(out / "scan.pdf")
        (path, _), = ocr.run_ocr([str(out / "scan.pdf")], lambda f: str(out), ["eng"], "pdf")
        text = pymupdf.open(path)[0].get_text()
        assert "quick brown fox" in text.lower(), text
        return "languages: " + ", ".join(ocr.installed_languages())
    step("ocr", ocr_test)
    (out / "selftest.txt").write_text("\n".join(lines), encoding="utf-8")
    return 0 if ok else 1


def main():
    multiprocessing.freeze_support()  # pdf2docx may use worker processes inside the .exe
    if len(sys.argv) > 2 and sys.argv[1] == "--selftest":
        sys.exit(selftest(sys.argv[2]))

    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import QApplication

    from pdftoolkit import APP_NAME, APP_ORG
    from pdftoolkit.paths import app_dir, data_dir
    from pdftoolkit.ui import theme
    from pdftoolkit.ui.main_window import MainWindow

    logging.basicConfig(filename=str(data_dir() / "pdftoolkit.log"), level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    try:  # own taskbar icon instead of Python's
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PDFToolkit.App")
    except Exception:
        pass

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_ORG)
    app.setStyle("Fusion")
    app.setPalette(theme.palette())
    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(theme.QSS)
    ico = app_dir() / "assets" / "icon.ico"
    if ico.exists():
        app.setWindowIcon(QIcon(str(ico)))
    win = MainWindow()
    win.show()
    # files passed on the command line (e.g. "Open with") go to the matching tool
    files = [a for a in sys.argv[1:] if not a.startswith("-")]
    if files:
        win.home._files_in(files)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
