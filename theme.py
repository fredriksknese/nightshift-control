"""Colours, fonts and stylesheet, taken from nightshift-home.com."""
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette

INK, INK2, INK3, INK4 = "#060818", "#0b0f27", "#131a3d", "#1c2452"
LINE, LINE2 = "rgba(196,214,255,33)", "rgba(196,214,255,64)"
MOON, TEXT, MUTE = "#eef3ff", "#d9e1ff", "#8790c4"
SODIUM, SCREEN, ROSE, MINT = "#ffb547", "#74f4ff", "#ff5c8a", "#86ffb5"

STATE = {"running": SCREEN, "scheduled": SODIUM, "failed": ROSE, "off": "#3a4378",
         "ok": MINT, "warn": SODIUM}


def load_fonts():
    for f in sorted((Path(__file__).parent / "fonts").glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(f))


def display(px):
    f = QFont(["Big Shoulders Display Black", "Big Shoulders Display", "Impact"])
    f.setPixelSize(px)
    f.setWeight(QFont.Weight.Black)
    f.setCapitalization(QFont.Capitalization.AllUppercase)
    return f


def mono(px, weight=400, spacing=0.0, upper=False):
    f = QFont(["IBM Plex Mono", "monospace"])
    f.setPixelSize(px)
    f.setWeight(QFont.Weight(weight))
    if spacing:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    if upper:
        f.setCapitalization(QFont.Capitalization.AllUppercase)
    return f


def sans(px, weight=400):
    f = QFont(["IBM Plex Sans", "sans-serif"])
    f.setPixelSize(px)
    f.setWeight(QFont.Weight(weight))
    return f


def palette():
    p = QPalette()
    R = QPalette.ColorRole
    for role, c in ((R.Window, INK), (R.WindowText, TEXT), (R.Base, INK), (R.Text, TEXT),
                    (R.Button, INK3), (R.ButtonText, MOON), (R.Highlight, SODIUM),
                    (R.HighlightedText, INK), (R.PlaceholderText, MUTE),
                    (R.ToolTipBase, INK), (R.ToolTipText, SCREEN)):
        p.setColor(role, QColor(c))
    return p


QSS = f"""
QToolTip {{ background: {INK}; color: {SCREEN}; border: 1px solid {SCREEN}; padding: 5px 8px; }}
#nav {{ background: {INK}; border-bottom: 1px solid {LINE}; }}
#side {{ background: {INK2}; border-right: 1px solid {LINE}; }}
QDialog {{ background: {INK2}; }}

QListWidget {{ background: transparent; border: 0; outline: 0; }}

QPushButton {{ background: transparent; color: {MOON}; border: 1px solid {LINE2};
  border-radius: 3px; padding: 10px 16px; }}
QPushButton:hover {{ border-color: {MOON}; }}
QPushButton:focus {{ border-color: {SCREEN}; }}
QPushButton:disabled {{ color: {MUTE}; border-color: {LINE}; }}
QPushButton[kind="primary"] {{ background: {SODIUM}; color: {INK}; border-color: {SODIUM}; }}
QPushButton[kind="primary"]:hover {{ background: #ffd08a; border-color: #ffd08a; }}
QPushButton[kind="primary"]:focus {{ border-color: {MOON}; }}
QPushButton[kind="primary"]:disabled {{ background: {INK4}; color: {MUTE}; border-color: {INK4}; }}
QPushButton[kind="danger"] {{ color: {ROSE}; border-color: {ROSE}; }}
QPushButton[kind="danger"]:hover {{ background: {ROSE}; color: {INK}; }}

QLineEdit {{ background: {INK}; color: {MOON}; border: 1px solid {LINE2}; border-radius: 3px;
  padding: 8px 10px; selection-background-color: {SODIUM}; selection-color: {INK}; }}
QLineEdit:focus {{ border-color: {SODIUM}; }}

QPlainTextEdit {{ background: #05061a; color: {TEXT}; border: 1px solid {LINE};
  border-radius: 3px; padding: 8px; }}
QPlainTextEdit:focus {{ border-color: {LINE2}; }}
#warn {{ background: rgba(255,181,71,26); border: 1px solid rgba(255,181,71,110); border-radius: 3px;
  color: {SODIUM}; padding: 10px 12px; }}
#error {{ background: rgba(255,92,138,26); border: 1px solid {ROSE}; border-radius: 3px;
  color: {ROSE}; padding: 10px 12px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle {{ background: {INK4}; border-radius: 4px; min-height: 30px; min-width: 30px; }}
QScrollBar::handle:hover {{ background: {MUTE}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QSplitter::handle {{ background: transparent; }}
"""
