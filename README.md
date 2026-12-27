# PDF Toolkit

A free, offline PDF toolkit for Windows. It doesn't need an account, has no watermarks on your output and no subscription, and your files never leave your computer.

## What it does

| Category | Tools |
|---|---|
| Convert | PDF → Word · Word/Excel/PowerPoint → PDF · PDF → images · Images → PDF |
| Organize | Merge · Split · Rotate, reorder & delete pages · Compress · Page numbers |
| Edit & sign | Edit text in place (keeps its font, bold, size and colour) · Add text, images, drawings, highlights, shapes · Sign one page, chosen pages or all pages · White-out · Undo/redo |
| Watermark | Add text or logo watermarks (live preview) · Remove watermarks |
| Security | Password-protect (AES-256) · Unlock |
| OCR | Make scanned PDFs and phone photos searchable · Scan → Word or text · Fixes sideways pages · English built in, 25+ more languages as free downloads (Urdu, Arabic, Hindi, …) |

## Installing (for people you share it with)

1. Download `PDF-Toolkit-Setup.exe` (or the portable `.zip`) from the Releases page.
2. Windows may show **"Windows protected your PC"** because the app isn't signed with a paid certificate. Click **More info → Run anyway**.
3. The installer doesn't need admin rights, and you can choose any drive.

**Word → PDF** works on its own for .docx files. For .doc, .odt, .rtf, Excel and PowerPoint it needs [LibreOffice](https://www.libreoffice.org/download/) (free). Every other tool works on its own.

## Building it yourself

Requires Python 3.12. From this folder:

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt pyinstaller
powershell -ExecutionPolicy Bypass -File build\build.ps1
```

- The app is built to `dist\PDF Toolkit\`.
- If [Inno Setup 6](https://jrsoftware.org/isdl.php) (free) is installed, the same script also makes `dist\PDF-Toolkit-Setup.exe`.
- To run from source: `.venv\Scripts\python main.py`.
- Tests: `.venv\Scripts\python tests\smoke_test.py` checks the engine. `tests\ui_snapshots.py` saves a picture of each screen.

## License

GNU AGPL v3 (see `LICENSE`), because the app is built on PyMuPDF. If you share the app, you must also offer its source code, for example by keeping this repository public.

It uses these libraries: PySide6 (LGPL), PyMuPDF with Tesseract OCR (AGPL / Apache-2.0), python-docx (MIT), Pillow (MIT-CMU), and LibreOffice (MPL, optional, not bundled). Fonts: Poppins and Inter (SIL Open Font License, see `assets/fonts`).
