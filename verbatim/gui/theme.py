"""Apparence « Studio » : graphite presque noir, angles nets, vert-de-gris en accent,
rose poudré, terracotta et lie-de-vin en complémentaires. Typographie : Inter pour
l'interface, Newsreader (à empattements) pour la lecture, IBM Plex Mono pour les minutages."""
from __future__ import annotations

from pathlib import Path

# Fonds et filets
BG = "#0B0C0F"
SURFACE = "#0F1014"
CARD = "#121418"
RAISED = "#15171C"
HOVER = "#1A1D23"
LINE = "#1E2128"
LINE_STRONG = "#2E323B"
# Texte
TEXT = "#E8E6E1"
TEXT_SOFT = "#D5D2CB"
MUTED = "#A3A7B0"
FAINT = "#8A8F99"
# Palette
ACCENT = "#95B3A6"        # vert-de-gris
ACCENT_HOVER = "#A9C4B8"
ACCENT_SOFT = "#B8D0C5"
ACCENT_INK = "#0F1A16"
ACCENT_BG = "#131C19"
ACCENT_LINE = "#2F4540"
ROSE = "#D9A7A0"          # rose poudré
TERRACOTTA = "#C97A63"
PRUNE = "#6E3B49"         # lie-de-vin
PRUNE_BG = "#2A1820"
RADIUS = 3

# Noms historiques (utilisés ailleurs dans le code) : même rôle, nouvelle palette
VIOLET = ACCENT
VIOLET_HOVER = ACCENT_HOVER
VIOLET_SOFT = ACCENT_SOFT
AMBER = ROSE
AMBER_INK = ACCENT_INK
GREEN = ACCENT
ACTIVE_BG = "#121419"
ACTIVE_LINE = ACCENT

TITLE_FONT = "Newsreader"
BODY_FONT = "Inter"
MONO_FONT = "IBM Plex Mono"


def ink_for(color: str) -> str:
    """Texte lisible sur une pastille de couleur (avatars)."""
    c = color.lstrip("#")
    r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    return "#0B0C0F" if (0.299 * r + 0.587 * g + 0.114 * b) > 140 else "#ffffff"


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
    for name in (TITLE_FONT, "Georgia", BODY_FONT, "Segoe UI"):
        if name in families:
            return name
    return "sans-serif"


def mono_family() -> str:
    from PySide6.QtGui import QFontDatabase

    families = set(QFontDatabase.families())
    for name in (MONO_FONT, "JetBrains Mono", "Cascadia Mono", "Consolas"):
        if name in families:
            return name
    return "monospace"


def stylesheet() -> str:
    t, m = title_family(), mono_family()
    r = RADIUS
    return f"""
* {{ font-family: "{BODY_FONT}", "Segoe UI", sans-serif; }}
QWidget {{ color: {TEXT}; font-size: 10pt; }}
QMainWindow, QStackedWidget, QWidget#page, QWidget#editorContainer, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {BG}; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {LINE_STRONG}; padding: 5px 7px; border-radius: 2px; }}

QMenuBar {{ background: #08090B; color: {MUTED}; border-bottom: 1px solid {LINE}; padding: 1px 6px; }}
QMenuBar::item {{ padding: 5px 9px; border-radius: 2px; background: transparent; }}
QMenuBar::item:selected {{ background: {HOVER}; color: {TEXT}; }}
QMenu {{ background: {CARD}; border: 1px solid {LINE_STRONG}; border-radius: 2px; padding: 4px; }}
QMenu::item {{ padding: 6px 28px 6px 14px; border-radius: 2px; }}
QMenu::item:selected {{ background: {HOVER}; color: {TEXT}; }}
QMenu::item:disabled {{ color: #5E626B; }}
QMenu::separator {{ height: 1px; background: {LINE}; margin: 4px 6px; }}
QMenu::indicator {{ width: 13px; height: 13px; left: 6px; }}

QLabel#brand {{ font-size: 10.5pt; font-weight: 600; letter-spacing: 0.3px; }}
QLabel#h1 {{ font-family: "{t}"; font-size: 25pt; font-weight: 400; }}
QLabel#h2 {{ font-family: "{t}"; font-size: 16pt; font-weight: 400; }}
QLabel#h3 {{ font-size: 10.5pt; font-weight: 600; }}
QLabel#kicker {{ color: {ACCENT}; font-size: 8pt; font-weight: 600; letter-spacing: 2px; }}
QLabel#lead {{ color: {MUTED}; font-size: 11pt; }}
QLabel#muted, QLabel#hint {{ color: {FAINT}; }}
QLabel#section {{ color: {FAINT}; font-size: 7.5pt; font-weight: 600; letter-spacing: 1.6px; }}
QScrollArea#plainScroll, QScrollArea#plainScroll > QWidget > QWidget#page {{ background: transparent; }}
QLabel#badge {{ background: {PRUNE_BG}; border: 1px solid {PRUNE}; color: {ROSE}; border-radius: 2px; padding: 2px 8px; font-size: 8.5pt; font-weight: 600; }}
QLabel#mono {{ font-family: "{m}"; color: {FAINT}; font-size: 8.5pt; }}
QLabel#bigNumber {{ font-size: 18pt; font-weight: 500; color: {ROSE}; }}

QPushButton {{ background: {RAISED}; border: 1px solid {LINE_STRONG}; border-radius: {r}px; padding: 7px 14px; color: {TEXT}; font-weight: 500; }}
QPushButton:hover {{ background: {HOVER}; border-color: #3A3F4A; }}
QPushButton:pressed {{ background: #20242B; }}
QPushButton:disabled {{ color: #5E626B; border-color: {LINE}; background: {SURFACE}; }}
QPushButton:focus {{ border-color: {ACCENT}; }}
QPushButton#primary {{ background: {TEXT}; border: 1px solid {TEXT}; color: {BG}; font-weight: 600; }}
QPushButton#primary:hover {{ background: #FFFFFF; }}
QPushButton#amber {{ background: {ACCENT}; border: 1px solid {ACCENT}; color: {ACCENT_INK}; font-weight: 600; }}
QPushButton#amber:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton#ghost {{ background: transparent; border: 1px dashed {ACCENT_LINE}; color: {ACCENT_SOFT}; }}
QPushButton#ghost:hover {{ border-style: solid; border-color: {ACCENT}; }}
QPushButton#flat {{ background: transparent; border: none; color: {ACCENT_SOFT}; padding: 3px 6px; }}
QPushButton#flat:hover {{ color: {TEXT}; text-decoration: underline; }}
QPushButton#seg {{ background: {RAISED}; border: 1px solid {LINE_STRONG}; color: {MUTED}; }}
QPushButton#seg:checked {{ background: {ACCENT_BG}; border: 1px solid {ACCENT}; color: {TEXT}; }}
QPushButton#choiceCard {{ text-align: left; padding: 11px 13px; background: {RAISED}; border: 1px solid {LINE_STRONG}; }}
QPushButton#choiceCard:checked {{ background: {ACCENT_BG}; border: 1px solid {ACCENT}; }}
QPushButton#timeChip {{ font-family: "{m}"; font-size: 8.5pt; color: {FAINT}; background: transparent; border: none; border-radius: 2px; padding: 1px 4px; font-weight: 400; }}
QPushButton#timeChip:hover {{ color: {TEXT}; background: {HOVER}; }}
QPushButton#tagChip {{ background: transparent; border: 1px solid {LINE_STRONG}; color: {TEXT_SOFT}; border-radius: 2px; padding: 2px 8px; font-size: 8.5pt; font-weight: 500; }}
QPushButton#tagChip:hover {{ border-color: {ACCENT}; color: {TEXT}; }}
QPushButton#tinyAction {{ background: transparent; border: 1px solid transparent; color: {FAINT}; border-radius: 2px; padding: 3px 7px; font-size: 8.5pt; font-weight: 500; }}
QPushButton#tinyAction:hover {{ border-color: {LINE_STRONG}; color: {TEXT}; }}
QPushButton#star {{ background: transparent; border: none; color: #5E626B; font-size: 12pt; padding: 0 6px; }}
QPushButton#star:checked {{ color: {ROSE}; }}
QPushButton#star:hover {{ color: {ROSE}; }}
QToolButton {{ background: {RAISED}; border: 1px solid {LINE_STRONG}; border-radius: {r}px; color: {TEXT}; }}
QToolButton:hover {{ background: {HOVER}; }}
QToolButton#play {{ background: {TEXT}; border: none; border-radius: {r}px; }}
QToolButton#play:hover {{ background: #FFFFFF; }}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QPlainTextEdit#field, QKeySequenceEdit {{ background: {SURFACE}; border: 1px solid {LINE_STRONG}; border-radius: {r}px; padding: 6px 10px; color: {TEXT}; selection-background-color: {ACCENT_LINE}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QDateEdit:focus, QPlainTextEdit#field:focus {{ border-color: {ACCENT}; }}
QLineEdit#search {{ padding-left: 8px; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox QAbstractItemView {{ background: {CARD}; border: 1px solid {LINE_STRONG}; selection-background-color: {HOVER}; outline: none; padding: 3px; }}
QCheckBox, QRadioButton {{ color: {TEXT_SOFT}; spacing: 8px; }}
QCheckBox::indicator {{ width: 14px; height: 14px; border-radius: 2px; border: 1px solid #3A3F4A; background: {SURFACE}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QRadioButton::indicator {{ width: 14px; height: 14px; border-radius: 7px; border: 1px solid #3A3F4A; background: {SURFACE}; }}
QRadioButton::indicator:checked {{ background: {ACCENT}; border: 3px solid {SURFACE}; }}
QSlider::groove:horizontal {{ height: 3px; background: {LINE_STRONG}; border-radius: 0; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 0; }}
QSlider::handle:horizontal {{ background: {TEXT}; width: 3px; margin: -6px 0; border-radius: 0; }}
QProgressBar {{ background: {LINE_STRONG}; border: none; border-radius: 0; max-height: 4px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 0; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {LINE_STRONG}; border-radius: 0; min-height: 40px; }}
QScrollBar::handle:vertical:hover {{ background: #4A4F59; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; width: 0; background: none; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {LINE_STRONG}; border-radius: 0; min-width: 40px; }}
QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget::item {{ border-radius: 0; padding: 0; margin: 0 0 4px 0; }}
QListWidget::item:selected, QListWidget::item:hover {{ background: transparent; }}
QTableWidget {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 0; gridline-color: {LINE}; selection-background-color: {HOVER}; }}
QHeaderView::section {{ background: #101216; color: {FAINT}; border: none; border-bottom: 1px solid {LINE}; padding: 7px 8px; font-weight: 500; font-size: 8pt; letter-spacing: 1px; }}

QFrame#panel {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 0; }}
QFrame#card {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 2px; }}
QFrame#card:hover {{ border-color: {LINE_STRONG}; }}
QFrame#header {{ background: {SURFACE}; border-bottom: 1px solid {LINE}; }}
QFrame#sidebar {{ background: {SURFACE}; border-right: 1px solid {LINE}; }}
QFrame#playerBar {{ background: {SURFACE}; border-top: 1px solid {LINE}; }}
QFrame#turnCard {{ background: transparent; border: none; border-top: 1px solid #16181D; border-radius: 0; }}
QFrame#turnCard[active="true"] {{ background: {ACTIVE_BG}; border: none; border-top: 1px solid #16181D; border-left: 2px solid {ACCENT}; }}
QFrame#dropZone {{ background: {SURFACE}; border: 1px dashed #3A3F4A; border-radius: 0; }}
QFrame#dropZone[hover="true"] {{ background: {ACCENT_BG}; border-color: {ACCENT}; }}
QFrame#notice {{ background: {PRUNE_BG}; border: 1px solid {PRUNE}; border-radius: 2px; }}
QFrame#notice QLabel {{ color: #F2D9DD; }}
QDialog {{ background: {CARD}; }}
QPlainTextEdit#turnText {{ background: transparent; border: none; color: {TEXT_SOFT}; font-family: "{t}"; font-size: 13pt; selection-background-color: {ACCENT_LINE}; }}
QFrame#turnCard[active="true"] QPlainTextEdit#turnText {{ color: #F1EFEA; }}
"""
