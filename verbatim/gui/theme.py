"""Apparence premium : fond nuit violette, accent violet, complémentaire ambre."""
from __future__ import annotations

from pathlib import Path

BG = "#0d0a1a"
SURFACE = "#120d24"
CARD = "#151029"
RAISED = "#1c1633"
LINE = "#241d3d"
LINE_STRONG = "#332a57"
TEXT = "#f4f1ff"
TEXT_SOFT = "#ddd8f2"
MUTED = "#b9b2d6"
FAINT = "#8f87b3"
VIOLET = "#7c5cff"
VIOLET_HOVER = "#6b4cf0"
VIOLET_SOFT = "#c4b5fd"
AMBER = "#f5c451"
AMBER_INK = "#241a00"
GREEN = "#5ee0a8"
ACTIVE_BG = "#1c1538"
ACTIVE_LINE = "#6d55d9"

TITLE_FONT = "Space Grotesk"
BODY_FONT = "Inter"
MONO_FONT = "JetBrains Mono"


def ink_for(color: str) -> str:
    """Texte lisible sur une pastille de couleur (avatars)."""
    c = color.lstrip("#")
    r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    return "#1a1430" if (0.299 * r + 0.587 * g + 0.114 * b) > 140 else "#ffffff"


def load_fonts() -> None:
    from PySide6.QtGui import QFontDatabase

    folder = Path(__file__).resolve().parent.parent / "resources" / "fonts"
    if folder.exists():
        for f in sorted(folder.iterdir()):
            if f.suffix.lower() in (".ttf", ".otf"):
                QFontDatabase.addApplicationFont(str(f))


def title_family() -> str:
    from PySide6.QtGui import QFontDatabase

    families = set(QFontDatabase.families())
    for name in (TITLE_FONT, BODY_FONT, "Segoe UI"):
        if name in families:
            return name
    return "sans-serif"


def mono_family() -> str:
    from PySide6.QtGui import QFontDatabase

    families = set(QFontDatabase.families())
    for name in (MONO_FONT, "Cascadia Mono", "Consolas"):
        if name in families:
            return name
    return "monospace"


def stylesheet() -> str:
    t, m = title_family(), mono_family()
    return f"""
* {{ font-family: "{BODY_FONT}", "Segoe UI", sans-serif; }}
QWidget {{ color: {TEXT}; font-size: 10.5pt; }}
QMainWindow, QStackedWidget, QWidget#page, QWidget#editorContainer, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {BG}; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {LINE_STRONG}; padding: 6px; border-radius: 6px; }}

QMenuBar {{ background: {BG}; color: {MUTED}; border-bottom: 1px solid {LINE}; padding: 2px 8px; }}
QMenuBar::item {{ padding: 6px 10px; border-radius: 6px; background: transparent; }}
QMenuBar::item:selected {{ background: {RAISED}; color: {TEXT}; }}
QMenu {{ background: {CARD}; border: 1px solid {LINE_STRONG}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 7px 26px 7px 14px; border-radius: 6px; }}
QMenu::item:selected {{ background: #2a1f5c; }}
QMenu::item:disabled {{ color: #5f5880; }}
QMenu::separator {{ height: 1px; background: {LINE}; margin: 5px 8px; }}
QMenu::indicator {{ width: 14px; height: 14px; left: 6px; }}

QLabel#brand {{ font-family: "{t}"; font-size: 14pt; font-weight: 700; }}
QLabel#h1 {{ font-family: "{t}"; font-size: 30pt; font-weight: 700; }}
QLabel#h2 {{ font-family: "{t}"; font-size: 15pt; font-weight: 600; }}
QLabel#h3 {{ font-family: "{t}"; font-size: 12.5pt; font-weight: 600; }}
QLabel#kicker {{ color: {VIOLET_SOFT}; font-size: 9pt; font-weight: 700; letter-spacing: 2px; }}
QLabel#lead {{ color: {MUTED}; font-size: 12pt; }}
QLabel#muted, QLabel#hint {{ color: {FAINT}; }}
QLabel#section {{ color: {FAINT}; font-size: 8.5pt; font-weight: 700; letter-spacing: 1.5px; }}
QScrollArea#plainScroll, QScrollArea#plainScroll > QWidget > QWidget#page {{ background: transparent; }}
QLabel#badge {{ background: #1f1a0b; border: 1px solid #4a3c12; color: {AMBER}; border-radius: 13px; padding: 4px 12px; font-size: 9pt; font-weight: 600; }}
QLabel#mono {{ font-family: "{m}"; color: {FAINT}; font-size: 9pt; }}
QLabel#bigNumber {{ font-family: "{t}"; font-size: 22pt; font-weight: 700; color: {AMBER}; }}

QPushButton {{ background: {RAISED}; border: 1px solid {LINE_STRONG}; border-radius: 10px; padding: 9px 16px; color: #e6e1ff; font-weight: 600; }}
QPushButton:hover {{ background: #241c42; border-color: #4a3b8f; }}
QPushButton:pressed {{ background: #2a1f5c; }}
QPushButton:disabled {{ color: #5f5880; border-color: {LINE}; }}
QPushButton:focus {{ border-color: {VIOLET}; }}
QPushButton#primary {{ background: {VIOLET}; border: 1px solid {VIOLET}; color: white; }}
QPushButton#primary:hover {{ background: {VIOLET_HOVER}; }}
QPushButton#amber {{ background: {AMBER}; border: 1px solid {AMBER}; color: {AMBER_INK}; font-weight: 700; }}
QPushButton#amber:hover {{ background: #ffd36b; }}
QPushButton#ghost {{ background: transparent; border: 1px dashed #4a3b8f; color: {VIOLET_SOFT}; }}
QPushButton#flat {{ background: transparent; border: none; color: {VIOLET_SOFT}; padding: 4px 8px; }}
QPushButton#flat:hover {{ color: white; text-decoration: underline; }}
QPushButton#seg {{ background: {RAISED}; border: 1px solid #2c2450; color: #c9c2e6; }}
QPushButton#seg:checked {{ background: #2a1f5c; border: 1px solid #8b72ff; color: white; }}
QPushButton#choiceCard {{ text-align: left; padding: 12px 14px; background: {RAISED}; border: 1px solid #2c2450; }}
QPushButton#choiceCard:checked {{ background: #2a1f5c; border: 1px solid #8b72ff; }}
QPushButton#timeChip {{ font-family: "{m}"; font-size: 9pt; color: {FAINT}; background: {RAISED}; border: none; border-radius: 6px; padding: 2px 8px; font-weight: 500; }}
QPushButton#timeChip:hover {{ color: {TEXT}; background: #2a1f5c; }}
QPushButton#tagChip {{ background: #221a45; border: 1px solid #3b2f6e; color: {VIOLET_SOFT}; border-radius: 11px; padding: 2px 10px; font-size: 9pt; font-weight: 600; }}
QPushButton#tagChip:hover {{ border-color: #8b72ff; color: white; }}
QPushButton#tinyAction {{ background: transparent; border: 1px solid transparent; color: {FAINT}; border-radius: 8px; padding: 3px 8px; font-size: 9pt; font-weight: 600; }}
QPushButton#tinyAction:hover {{ border-color: {LINE_STRONG}; color: {TEXT}; }}
QPushButton#star {{ background: transparent; border: none; color: #5f5880; font-size: 13pt; padding: 0 6px; }}
QPushButton#star:checked {{ color: {AMBER}; }}
QPushButton#star:hover {{ color: {AMBER}; }}
QToolButton {{ background: {RAISED}; border: 1px solid {LINE_STRONG}; border-radius: 12px; color: #e6e1ff; }}
QToolButton:hover {{ background: #241c42; }}
QToolButton#play {{ background: {VIOLET}; border: none; border-radius: 28px; }}
QToolButton#play:hover {{ background: {VIOLET_HOVER}; }}

QLineEdit, QComboBox, QSpinBox, QDateEdit, QPlainTextEdit#field {{ background: {RAISED}; border: 1px solid {LINE_STRONG}; border-radius: 10px; padding: 7px 12px; color: {TEXT}; selection-background-color: #4a3b8f; }}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QPlainTextEdit#field:focus {{ border-color: {VIOLET}; }}
QLineEdit#search {{ padding-left: 8px; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox QAbstractItemView {{ background: {CARD}; border: 1px solid {LINE_STRONG}; selection-background-color: #2a1f5c; outline: none; padding: 4px; }}
QCheckBox {{ color: {MUTED}; spacing: 8px; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 5px; border: 1px solid {LINE_STRONG}; background: {RAISED}; }}
QCheckBox::indicator:checked {{ background: {VIOLET}; border-color: {VIOLET}; }}
QSlider::groove:horizontal {{ height: 6px; background: {LINE}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {VIOLET}; border-radius: 3px; }}
QSlider::handle:horizontal {{ background: white; width: 16px; margin: -6px 0; border-radius: 8px; }}
QProgressBar {{ background: {LINE}; border: none; border-radius: 5px; height: 10px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {VIOLET}; border-radius: 5px; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 4px 2px; }}
QScrollBar::handle:vertical {{ background: #2c2450; border-radius: 4px; min-height: 40px; }}
QScrollBar::handle:vertical:hover {{ background: #4a3b8f; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: none; }}
QScrollBar:horizontal {{ height: 0; }}
QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget::item {{ border-radius: 12px; padding: 0; margin: 0 0 6px 0; }}
QListWidget::item:selected, QListWidget::item:hover {{ background: transparent; }}
QTableWidget {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 12px; gridline-color: {LINE}; selection-background-color: #2a1f5c; }}
QHeaderView::section {{ background: {CARD}; color: {FAINT}; border: none; border-bottom: 1px solid {LINE}; padding: 8px; font-weight: 600; }}

QFrame#panel {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 20px; }}
QFrame#card {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 14px; }}
QFrame#card:hover {{ border-color: #3b2f6e; }}
QFrame#header {{ background: {BG}; border-bottom: 1px solid {LINE}; }}
QFrame#sidebar {{ background: {BG}; border-right: 1px solid {LINE}; }}
QFrame#playerBar {{ background: {SURFACE}; border-top: 1px solid {LINE}; }}
QFrame#turnCard {{ background: {SURFACE}; border: 1px solid #211a38; border-radius: 16px; }}
QFrame#turnCard[active="true"] {{ background: {ACTIVE_BG}; border: 1px solid {ACTIVE_LINE}; }}
QFrame#dropZone {{ background: #140f27; border: 2px dashed #5b46b8; border-radius: 22px; }}
QFrame#dropZone[hover="true"] {{ background: #1c1538; border-color: {AMBER}; }}
QFrame#notice {{ background: #1f1a0b; border: 1px solid #4a3c12; border-radius: 12px; }}
QFrame#notice QLabel {{ color: #f3dfa6; }}
QDialog {{ background: {CARD}; }}
QPlainTextEdit#turnText {{ background: transparent; border: none; color: {TEXT_SOFT}; font-size: 12pt; selection-background-color: #4a3b8f; }}
QFrame#turnCard[active="true"] QPlainTextEdit#turnText {{ color: white; }}
"""
