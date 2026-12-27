# PyInstaller build recipe.  Run build\build.ps1 rather than calling this directly.
from pathlib import Path

ROOT = Path(SPECPATH).parent

# Qt parts this app never uses (keeps the download small)
UNUSED_QT = ("Qt6Quick", "Qt6Qml", "Qt6Pdf", "Qt6WebEngine", "Qt6VirtualKeyboard", "Qt6Multimedia",
             "Qt6Charts", "Qt6DataVis", "Qt63D", "Qt6Bluetooth", "Qt6Sql", "Qt6Designer", "Qt6Positioning",
             "Qt6Sensors", "Qt6SerialPort", "Qt6Test", "Qt6Location", "Qt6ShaderTools", "Qt6Spatial",
             "Qt6Graphs", "Qt6Scxml", "Qt6RemoteObjects", "Qt6WebChannel", "Qt6WebSockets", "Qt6Help",
             "opengl32sw", "Qt6Network", "Qt6OpenGL")

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "assets" / "icon.ico"), "assets"),
           (str(ROOT / "assets" / "tessdata"), "assets/tessdata"),
           (str(ROOT / "assets" / "fonts"), "assets/fonts"), (str(ROOT / "assets" / "ui"), "assets/ui"),
           (str(ROOT / "LICENSE"), ".")],
    hiddenimports=["PySide6.QtSvg"],
    excludes=["tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml",
              "PySide6.QtQuick", "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtPdf",
              "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtBluetooth", "PySide6.QtSql",
              "PySide6.QtNetwork", "PySide6.QtOpenGL", "pymupdf4llm", "pymupdf.layout", "matplotlib",
              "pandas", "IPython", "pytest",
              # the old pdf2docx engine and what it pulled in (the app has its own Word engine now)
              "pdf2docx", "cv2", "numpy", "fire", "fontTools"],
    noarchive=False,
)
a.binaries = [b for b in a.binaries if not any(Path(b[0]).name.startswith(q) for q in UNUSED_QT)]
a.datas = [d for d in a.datas if "translations" not in d[0].replace("\\", "/").split("/")[-2:-1]
           and not any(Path(d[0]).name.startswith(q) for q in UNUSED_QT)]

pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="PDF Toolkit",
    icon=str(ROOT / "assets" / "icon.ico"),
    console=False,
    version=str(ROOT / "build" / "version_info.txt"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="PDF Toolkit", strip=False, upx=False)
