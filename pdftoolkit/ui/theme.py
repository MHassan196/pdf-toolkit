"""Dark theme colours and the app-wide Qt style sheet."""
from PySide6.QtGui import QColor, QPalette

BG = "#0E1014"
SIDEBAR = "#12151A"
SURFACE = "#171A20"
RAISED = "#1E2229"
SELECTED = "#272C34"
BORDER = "#242931"
BORDER_STRONG = "#2E343D"
TEXT = "#E8EAEE"
TEXT_SOFT = "#D5D9DF"
SUB = "#A3AAB5"
MUTED = "#8A919D"
ACCENT = "#E5484D"
ACCENT_HOVER = "#CC3B40"
ACCENT_TEXT = "#F07A72"
SUCCESS = "#4CC88A"
CANVAS = "#0B0D10"

FONT = "Segoe UI Variable Text, Segoe UI, Inter, sans-serif"

QSS = f"""
* {{ font-family: {FONT}; font-size: 13px; color: {TEXT}; outline: 0; }}
QMainWindow, #Page {{ background: {BG}; }}
QWidget#Sidebar, QWidget#Panel {{ background: {SIDEBAR}; }}
QWidget#Sidebar {{ border-right: 1px solid {BORDER}; }}
QWidget#Panel {{ border-left: 1px solid {BORDER}; }}
QWidget#Canvas {{ background: {CANVAS}; }}
QLabel {{ background: transparent; }}
QLabel#Brand {{ font-size: 15px; font-weight: 600; }}
QLabel#H1 {{ font-size: 22px; font-weight: 600; }}
QLabel#H2 {{ font-size: 14px; font-weight: 600; }}
QLabel#Eyebrow, QLabel#Muted {{ color: {MUTED}; font-size: 12px; }}
QLabel#Sub {{ color: {SUB}; }}
QLabel#Section {{ color: {MUTED}; font-size: 11px; font-weight: 600; letter-spacing: 1px; }}
QLabel#FieldLabel {{ color: {SUB}; font-size: 12px; }}
QLabel#Note {{ color: {MUTED}; font-size: 12px; }}
QLabel#Error {{ color: {ACCENT_TEXT}; font-size: 12px; }}

QPushButton {{ background: transparent; border: 1px solid {BORDER_STRONG}; border-radius: 8px;
  padding: 0 14px; min-height: 34px; color: {TEXT_SOFT}; font-weight: 500; }}
QPushButton:hover {{ background: {RAISED}; }}
QPushButton:pressed {{ background: {SELECTED}; }}
QPushButton:disabled {{ color: #5C626C; border-color: {BORDER}; }}
QPushButton#Primary {{ background: {ACCENT}; border: 0; color: white; font-weight: 600; min-height: 44px;
  border-radius: 10px; font-size: 14px; }}
QPushButton#Primary:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#Primary:disabled {{ background: #4A2422; color: #B9A3A1; }}
QPushButton#PrimarySmall {{ background: {ACCENT}; border: 0; color: white; font-weight: 600; }}
QPushButton#PrimarySmall:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#Ghost {{ border: 0; }}
QPushButton#Danger {{ border: 0; color: {ACCENT_TEXT}; text-align: left; padding: 0 6px; }}
QPushButton#Link {{ border: 0; color: {ACCENT_TEXT}; padding: 0; min-height: 0; font-weight: 600; }}
QPushButton#Link:hover {{ background: transparent; color: #FF9B94; }}
QPushButton#Nav {{ border: 0; text-align: left; padding: 0 12px; min-height: 38px; color: {SUB};
  font-size: 13px; }}
QPushButton#Nav:checked {{ background: {RAISED}; color: #F2F3F5; }}
QPushButton#Chip {{ border: 0; border-radius: 15px; min-height: 30px; padding: 0 13px; background: #1A1D23;
  color: {SUB}; font-size: 12px; }}
QPushButton#Chip:checked {{ background: {TEXT}; color: {BG}; }}
QPushButton#Seg {{ border: 0; border-radius: 6px; min-height: 30px; padding: 0 14px; color: {SUB}; }}
QPushButton#Seg:checked {{ background: {SELECTED}; color: #F2F3F5; }}
QPushButton#Tool {{ border: 0; border-radius: 7px; min-height: 34px; min-width: 34px; padding: 0 9px; color: {SUB}; }}
QPushButton#Tool:checked {{ background: {SELECTED}; color: #F2F3F5; }}
QPushButton#Card {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; text-align: left;
  padding: 0; min-height: 76px; max-height: 76px; }}
QPushButton#Card:hover {{ border-color: #3D444F; background: #1B1F26; }}
QWidget#TopBar {{ background: {SIDEBAR}; border-bottom: 1px solid {BORDER}; }}
QPushButton#TopNav {{ border: 0; border-radius: 8px; padding: 0 12px; min-height: 34px; color: {SUB}; }}
QPushButton#TopNav:hover {{ background: {RAISED}; color: {TEXT}; }}
QPushButton#TopNav:checked {{ background: {RAISED}; color: {TEXT}; }}
QPushButton#Back {{ border: 0; border-radius: 8px; padding: 0 10px 0 6px; min-height: 30px; color: {SUB};
  font-size: 12px; }}
QPushButton#Back:hover {{ background: {RAISED}; color: {TEXT}; }}
QPushButton#Row {{ border: 0; border-radius: 10px; text-align: left; padding: 0; min-height: 56px; max-height: 56px; }}
QPushButton#Row:hover {{ background: {RAISED}; }}
QPushButton#Row:checked {{ background: {SELECTED}; }}
QPushButton#Choice {{ border: 1px solid {BORDER}; border-radius: 10px; padding: 0; min-height: 52px;
  background: {SURFACE}; text-align: left; }}
QPushButton#Choice:hover {{ border-color: #3D444F; }}
QPushButton#Choice:checked {{ border: 1px solid {ACCENT}; background: #231A1C; }}
QLabel#SectionTitle {{ color: {SUB}; font-size: 12px; font-weight: 600; letter-spacing: 0.5px; }}
QLabel#Desc {{ color: {MUTED}; font-size: 12px; }}
QLabel#Pill {{ background: {RAISED}; color: {SUB}; border-radius: 10px; padding: 2px 9px; font-size: 11px; }}
QListWidget#PageGrid {{ background: {CANVAS}; border: 1px solid {BORDER}; border-radius: 12px; padding: 8px; }}
QListWidget#FileList {{ background: transparent; border: 0; }}
QFrame#FileBar {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; }}
QFrame#SegFrame {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 9px; }}
QFrame#DropZone {{ border: 1px dashed #343A44; border-radius: 12px; background: transparent; }}
QFrame#DropZone[hover="true"] {{ border-color: {ACCENT_TEXT}; background: #1A1416; }}
QFrame#Box {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; }}
QFrame#Line {{ background: {BORDER}; max-height: 1px; min-height: 1px; border: 0; }}

QLineEdit, QSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{ background: {SURFACE}; border: 1px solid {BORDER_STRONG};
  border-radius: 8px; padding: 0 10px; min-height: 34px; color: {TEXT}; selection-background-color: #3B4A6B; }}
QPlainTextEdit, QTextEdit {{ padding: 8px; }}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: #565D69; }}
QLineEdit#Search {{ border-color: {BORDER}; }}
QComboBox::drop-down {{ border: 0; width: 24px; }}
QComboBox QAbstractItemView {{ background: {SURFACE}; border: 1px solid {BORDER_STRONG}; selection-background-color: {SELECTED}; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0; border: 0; }}

QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: 0; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #2E333C; border-radius: 3px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #2E333C; border-radius: 3px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; border: 0; }}

QListWidget {{ background: transparent; border: 0; }}
QListWidget#FileGrid::item {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px;
  color: {TEXT}; padding: 8px; margin: 6px; }}
QListWidget#FileGrid::item:selected {{ border: 1px solid {ACCENT}; background: #1C1A1E; }}
QListWidget#Thumbs::item {{ padding: 6px; border-radius: 6px; color: {MUTED}; }}
QListWidget#Thumbs::item:selected {{ background: {RAISED}; color: {TEXT}; }}
QListWidget#Langs::item {{ min-height: 30px; padding-left: 4px; }}
QListWidget#Langs::item:hover {{ background: {RAISED}; }}

QProgressBar {{ background: {SELECTED}; border: 0; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QSlider::groove:horizontal {{ height: 4px; background: #2E333C; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: white; width: 16px; height: 16px; margin: -6px 0; border-radius: 8px; }}
QMenu {{ background: {SURFACE}; border: 1px solid {BORDER_STRONG}; padding: 6px; border-radius: 8px; }}
QMenu::item {{ padding: 8px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {SELECTED}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 8px; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {BORDER_STRONG}; padding: 4px 8px; }}
QDialog, QMessageBox {{ background: {SIDEBAR}; }}
QCheckBox {{ spacing: 8px; }}
"""


def palette() -> QPalette:
    p = QPalette()
    roles = {
        QPalette.Window: BG, QPalette.WindowText: TEXT, QPalette.Base: SURFACE, QPalette.AlternateBase: RAISED,
        QPalette.Text: TEXT, QPalette.Button: SURFACE, QPalette.ButtonText: TEXT, QPalette.Highlight: "#3B4A6B",
        QPalette.HighlightedText: TEXT, QPalette.ToolTipBase: RAISED, QPalette.ToolTipText: TEXT,
        QPalette.PlaceholderText: MUTED, QPalette.Link: ACCENT_TEXT,
    }
    for role, color in roles.items():
        p.setColor(role, QColor(color))
    return p
