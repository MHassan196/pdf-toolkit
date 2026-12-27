"""Light theme: one accent colour, neutral surfaces, Poppins for headings and Inter for text.

Every screen takes its colours from here, so the look stays consistent: white cards on a soft grey-blue
canvas, indigo for anything you can act on, red only for things that delete.
"""
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette

# surfaces
BG = "#F4F6FA"            # window background
SIDEBAR = "#FFFFFF"
SURFACE = "#FFFFFF"       # cards, inputs
RAISED = "#F2F4F7"        # hover
SELECTED = "#EEF0FF"      # selected rows, checked segments
CANVAS = "#E9ECF2"        # behind page previews
BORDER = "#E4E7EC"
BORDER_STRONG = "#D0D5DD"
# text
TEXT = "#101828"
TEXT_SOFT = "#344054"
SUB = "#475467"
MUTED = "#667085"
# the one accent colour
ACCENT = "#4F46E5"
ACCENT_HOVER = "#4338CA"
ACCENT_PRESSED = "#3730A3"
ACCENT_SOFT = "#EEF0FF"
ACCENT_TEXT = "#4338CA"
# states
SUCCESS = "#079455"
SUCCESS_SOFT = "#ECFDF3"
DANGER = "#D92D20"
DANGER_SOFT = "#FEF3F2"

HEAD_FONT = "Poppins"
BODY_FONT = "Inter"
FONT = f"{BODY_FONT}, Segoe UI, sans-serif"
HEAD = f"{HEAD_FONT}, {BODY_FONT}, Segoe UI, sans-serif"

QSS = f"""
* {{ font-family: {FONT}; font-size: 13px; color: {TEXT}; outline: 0; }}
QMainWindow, #Page {{ background: {BG}; }}
QWidget#Sidebar {{ background: {SIDEBAR}; border-right: 1px solid {BORDER}; }}
QWidget#Panel {{ background: {SURFACE}; border-left: 1px solid {BORDER}; }}
QWidget#Canvas {{ background: {CANVAS}; }}
QLabel {{ background: transparent; }}

/* type */
QLabel#Brand {{ font-family: {HEAD}; font-size: 16px; font-weight: 600; color: {TEXT}; }}
QLabel#Hero {{ font-family: {HEAD}; font-size: 26px; font-weight: 600; color: {TEXT}; }}
QLabel#H1 {{ font-family: {HEAD}; font-size: 21px; font-weight: 600; color: {TEXT}; }}
QLabel#H2 {{ font-family: {HEAD}; font-size: 15px; font-weight: 600; color: {TEXT}; }}
QLabel#Eyebrow {{ color: {ACCENT}; font-size: 12px; font-weight: 600; }}
QLabel#Muted {{ color: {MUTED}; font-size: 12px; }}
QLabel#Sub {{ color: {SUB}; font-size: 13px; }}
QLabel#Section {{ color: {MUTED}; font-size: 11px; font-weight: 600; letter-spacing: 0.6px; }}
QLabel#SectionTitle {{ font-family: {HEAD}; color: {TEXT}; font-size: 14px; font-weight: 600; }}
QLabel#FieldLabel {{ color: {TEXT_SOFT}; font-size: 12px; font-weight: 600; }}
QLabel#Note {{ color: {MUTED}; font-size: 12px; }}
QLabel#Desc {{ color: {MUTED}; font-size: 12px; }}
QLabel#Error {{ color: {DANGER}; font-size: 12px; }}
QLabel#Pill {{ background: {ACCENT_SOFT}; color: {ACCENT_TEXT}; border-radius: 10px; padding: 2px 9px;
  font-size: 11px; font-weight: 600; }}

/* buttons */
QPushButton {{ background: {SURFACE}; border: 1px solid {BORDER_STRONG}; border-radius: 8px;
  padding: 0 14px; min-height: 36px; color: {TEXT_SOFT}; font-weight: 600; }}
QPushButton:hover {{ background: {RAISED}; }}
QPushButton:pressed {{ background: #E8EBF0; }}
QPushButton:disabled {{ color: #98A2B3; border-color: {BORDER}; background: #F9FAFB; }}
QPushButton#Primary {{ font-family: {HEAD}; background: {ACCENT}; border: 0; color: white; font-weight: 600;
  min-height: 46px; border-radius: 10px; font-size: 14px; }}
QPushButton#Primary:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#Primary:pressed {{ background: {ACCENT_PRESSED}; }}
QPushButton#Primary:disabled {{ background: #C7CAF5; color: white; }}
QPushButton#PrimarySmall {{ background: {ACCENT}; border: 0; color: white; font-weight: 600; }}
QPushButton#PrimarySmall:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#PrimarySmall:disabled {{ background: #C7CAF5; color: white; }}
QPushButton#Small {{ min-height: 32px; padding: 0 11px; font-size: 12px; border-radius: 8px; }}
QPushButton#Ghost {{ border: 0; background: transparent; }}
QPushButton#Ghost:hover {{ background: {RAISED}; }}
QPushButton#Danger {{ border: 0; background: transparent; color: {DANGER}; text-align: left; padding: 0 8px; }}
QPushButton#Danger:hover {{ background: {DANGER_SOFT}; }}
QPushButton#Link {{ border: 0; background: transparent; color: {ACCENT}; padding: 0; min-height: 0;
  font-weight: 600; }}
QPushButton#Link:hover {{ color: {ACCENT_PRESSED}; text-decoration: underline; background: transparent; }}

/* sidebar navigation */
QPushButton#Nav {{ border: 0; background: transparent; text-align: left; padding: 0 10px; min-height: 34px;
  color: {TEXT_SOFT}; font-size: 13px; font-weight: 500; border-radius: 8px; }}
QPushButton#Nav:hover {{ background: {RAISED}; color: {TEXT}; }}
QPushButton#Nav:checked {{ background: {ACCENT_SOFT}; color: {ACCENT_TEXT}; font-weight: 600; }}
QLabel#NavGroup {{ color: {MUTED}; font-size: 11px; font-weight: 600; letter-spacing: 0.6px; padding-left: 10px; }}

/* tabs, segments, chips */
QPushButton#Tab {{ border: 0; background: transparent; border-radius: 0; min-height: 38px; padding: 0 2px;
  margin-right: 22px; color: {MUTED}; font-weight: 600; border-bottom: 2px solid transparent; }}
QPushButton#Tab:hover {{ color: {TEXT}; background: transparent; }}
QPushButton#Tab:checked {{ color: {ACCENT}; border-bottom: 2px solid {ACCENT}; }}
QPushButton#Chip {{ border: 1px solid {BORDER_STRONG}; border-radius: 15px; min-height: 30px; padding: 0 13px;
  background: {SURFACE}; color: {TEXT_SOFT}; font-size: 12px; }}
QPushButton#Chip:checked {{ background: {ACCENT}; border-color: {ACCENT}; color: white; }}
QPushButton#Seg {{ border: 0; border-radius: 6px; min-height: 30px; padding: 0 14px; color: {SUB};
  background: transparent; }}
QPushButton#Seg:hover {{ color: {TEXT}; }}
QPushButton#Seg:checked {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER}; }}
QPushButton#Tool {{ border: 0; border-radius: 8px; min-height: 36px; min-width: 36px; padding: 0 9px;
  color: {SUB}; background: transparent; }}
QPushButton#Tool:hover {{ background: {RAISED}; }}
QPushButton#Tool:checked {{ background: {ACCENT_SOFT}; color: {ACCENT_TEXT}; }}

/* cards and rows */
QPushButton#Card {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; text-align: left;
  padding: 0; }}
QPushButton#Card:hover {{ border-color: #A5ACF4; background: #FCFCFF; }}
QPushButton#Card:pressed {{ background: {ACCENT_SOFT}; }}
QPushButton#Back {{ border: 0; background: transparent; border-radius: 8px; padding: 0 10px 0 4px;
  min-height: 30px; color: {MUTED}; font-size: 12px; font-weight: 600; }}
QPushButton#Back:hover {{ background: {RAISED}; color: {TEXT}; }}
QPushButton#Row {{ border: 0; background: transparent; border-radius: 10px; text-align: left; padding: 0;
  min-height: 58px; max-height: 58px; }}
QPushButton#Row:hover {{ background: {RAISED}; }}
QPushButton#Row:checked {{ background: {SELECTED}; }}
QPushButton#Choice {{ border: 1px solid {BORDER}; border-radius: 10px; padding: 0; min-height: 54px;
  background: {SURFACE}; text-align: left; }}
QPushButton#Choice:hover {{ border-color: {BORDER_STRONG}; background: #FCFCFD; }}
QPushButton#Choice:checked {{ border: 1.5px solid {ACCENT}; background: {ACCENT_SOFT}; }}

QFrame#Box, QFrame#FileBar {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; }}
QFrame#OptionsCard {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 14px; }}
QFrame#SegFrame {{ background: {RAISED}; border: 1px solid {BORDER}; border-radius: 9px; }}
QFrame#DropZone {{ border: 1.5px dashed #B4BAC6; border-radius: 14px; background: {SURFACE}; }}
QFrame#DropZone:hover {{ border-color: {ACCENT}; }}
QFrame#DropZone[hover="true"] {{ border-color: {ACCENT}; background: {ACCENT_SOFT}; }}
QFrame#Line {{ background: {BORDER}; max-height: 1px; min-height: 1px; border: 0; }}

/* inputs */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{ background: {SURFACE};
  border: 1px solid {BORDER_STRONG}; border-radius: 8px; padding: 0 10px; min-height: 36px; color: {TEXT};
  selection-background-color: #C7CAF5; selection-color: {TEXT}; }}
QPlainTextEdit, QTextEdit {{ padding: 8px; }}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {{ border-color: #98A2B3; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{ border: 1.5px solid {ACCENT}; }}
QLineEdit#Search {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 9px; }}
QLineEdit#Search:focus {{ background: {SURFACE}; border: 1.5px solid {ACCENT}; }}
QComboBox::drop-down {{ border: 0; width: 26px; }}
QComboBox QAbstractItemView {{ background: {SURFACE}; border: 1px solid {BORDER_STRONG};
  selection-background-color: {SELECTED}; selection-color: {TEXT}; padding: 4px; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0;
  border: 0; }}

/* scrolling */
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: 0; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #CDD2DA; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #AEB5C0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #CDD2DA; border-radius: 3px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none;
  border: 0; }}

/* lists */
QListWidget {{ background: transparent; border: 0; }}
QListWidget#PageGrid {{ background: {CANVAS}; border: 1px solid {BORDER}; border-radius: 14px; padding: 10px; }}
QListWidget#FileGrid {{ background: {CANVAS}; border: 1px solid {BORDER}; border-radius: 14px; padding: 10px; }}
QListWidget#FileGrid::item {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px;
  color: {TEXT}; padding: 8px; margin: 6px; }}
QListWidget#FileGrid::item:hover {{ border-color: #A5ACF4; }}
QListWidget#FileGrid::item:selected {{ border: 1.5px solid {ACCENT}; background: {ACCENT_SOFT}; color: {TEXT}; }}
QListWidget#FileList {{ background: transparent; border: 0; }}
QListWidget#FileList::item {{ border-radius: 8px; padding: 4px; color: {TEXT}; }}
QListWidget#FileList::item:hover {{ background: {RAISED}; }}
QListWidget#FileList::item:selected {{ background: {SELECTED}; color: {TEXT}; }}
QListWidget#Thumbs {{ background: {SURFACE}; border: 0; border-right: 1px solid {BORDER}; }}
QListWidget#Thumbs::item {{ padding: 6px; border-radius: 8px; color: {MUTED}; }}
QListWidget#Thumbs::item:hover {{ background: {RAISED}; }}
QListWidget#Thumbs::item:selected {{ background: {ACCENT_SOFT}; color: {ACCENT_TEXT}; }}
QListWidget::indicator, QTreeView::indicator {{ width: 16px; height: 16px; border: 1.5px solid {BORDER_STRONG};
  border-radius: 4px; background: white; }}
QListWidget::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT};
  image: url(__CHECK__); }}
QListWidget#Langs::item {{ min-height: 30px; padding-left: 4px; border-radius: 6px; }}
QListWidget#Langs::item:hover {{ background: {RAISED}; }}

/* bits */
QProgressBar {{ background: #E4E7EC; border: 0; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QSlider::groove:horizontal {{ height: 4px; background: #E4E7EC; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: white; border: 2px solid {ACCENT}; width: 14px; height: 14px;
  margin: -7px 0; border-radius: 9px; }}
QMenu {{ background: {SURFACE}; border: 1px solid {BORDER}; padding: 6px; border-radius: 10px; }}
QMenu::item {{ padding: 8px 18px; border-radius: 6px; color: {TEXT_SOFT}; }}
QMenu::item:selected {{ background: {RAISED}; color: {TEXT}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 8px; }}
QToolTip {{ background: {TEXT}; color: white; border: 0; padding: 5px 9px; border-radius: 6px; }}
QDialog, QMessageBox {{ background: {SURFACE}; }}
QCheckBox {{ spacing: 8px; color: {TEXT_SOFT}; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1.5px solid {BORDER_STRONG}; border-radius: 4px;
  background: white; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url(__CHECK__); }}
"""


def palette() -> QPalette:
    p = QPalette()
    roles = {
        QPalette.Window: BG, QPalette.WindowText: TEXT, QPalette.Base: SURFACE, QPalette.AlternateBase: RAISED,
        QPalette.Text: TEXT, QPalette.Button: SURFACE, QPalette.ButtonText: TEXT, QPalette.Highlight: ACCENT,
        QPalette.HighlightedText: "#FFFFFF", QPalette.ToolTipBase: TEXT, QPalette.ToolTipText: "#FFFFFF",
        QPalette.PlaceholderText: "#98A2B3", QPalette.Link: ACCENT, QPalette.Mid: BORDER_STRONG,
    }
    for role, color in roles.items():
        p.setColor(role, QColor(color))
    return p


def load_fonts() -> None:
    """Register the bundled Poppins and Inter (SIL Open Font License) with Qt."""
    from ..paths import app_dir
    folder = app_dir() / "assets" / "fonts"
    for f in sorted(Path(folder).glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(f))


def setup(app) -> None:
    """Fonts, palette and style sheet for the whole app."""
    load_fonts()
    app.setStyle("Fusion")
    app.setPalette(palette())
    f = QFont(BODY_FONT)
    f.setPixelSize(13)
    f.setHintingPreference(QFont.PreferNoHinting)
    app.setFont(f)
    from ..paths import app_dir
    check = (app_dir() / "assets" / "ui" / "check.svg").as_posix()
    app.setStyleSheet(QSS.replace("__CHECK__", check))
