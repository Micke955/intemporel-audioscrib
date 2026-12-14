"""Petits composants de l'interface : icônes, avatars, zone de dépôt, forme d'onde…"""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from . import theme

ICONS = {
    "wave": '<path d="M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "upload": '<path d="M12 15V4"/><path d="M7.5 8.5L12 4l4.5 4.5"/><path d="M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>',
    "download": '<path d="M12 4v11M7.5 10.5L12 15l4.5-4.5M5 20h14"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>',
    "shield": '<path d="M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
    "users": '<circle cx="9" cy="8" r="3.5"/><circle cx="17" cy="9.5" r="2.5"/><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6M15 20c0-2.5 1.2-4 4-4"/>',
    "pen": '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/>',
    "doc": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M9 13h6M9 17h4"/>',
    "back": '<path d="M15 18l-6-6 6-6"/>',
    "rewind": '<path d="M11 17l-5-5 5-5M18 17l-5-5 5-5"/>',
    "forward": '<path d="M13 17l5-5-5-5M6 17l5-5-5-5"/>',
    "refresh": '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 5v6h-6"/>',
    "keyboard": '<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>',
    "sparkle": '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M19 15l.7 2.3L22 18l-2.3.7L19 21l-.7-2.3L16 18l2.3-.7z"/>',
    "chip": '<rect x="7" y="7" width="10" height="10" rx="2"/><path d="M10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4"/>',
    "queue": '<path d="M4 6h16M4 12h16M4 18h10"/><path d="M18 16l3 2-3 2z"/>',
    "book": '<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z"/><path d="M4 19V5"/><path d="M9 7h6"/>',
    "tag": '<path d="M3 12V4h8l10 10-8 8z"/><circle cx="7.5" cy="8.5" r="1.3"/>',
    "note": '<path d="M5 4h14v12l-4 4H5z"/><path d="M15 20v-4h4M9 9h6M9 13h4"/>',
    "ear": '<path d="M7 10a5 5 0 1 1 10 0c0 3-3 4-3 7a3 3 0 0 1-6 0"/><path d="M10 10a2 2 0 1 1 4 0"/>',
    "trash": '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
    "up": '<path d="M6 15l6-6 6 6"/>',
    "down": '<path d="M6 9l6 6 6-6"/>',
    "check": '<path d="M5 12l5 5 9-10"/>',
    "eye": '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "eye_off": '<path d="M3 3l18 18"/><path d="M10.6 5.1A10.5 10.5 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-3.2 4.1M6.6 6.6A17 17 0 0 0 2 12s3.6 7 10 7a9.7 9.7 0 0 0 5.4-1.6"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
    "folder": '<path d="M3 6a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
}
FILLED = {
    "play": '<path d="M8 5.5v13a1 1 0 0 0 1.5.9l10-6.5a1 1 0 0 0 0-1.7l-10-6.6A1 1 0 0 0 8 5.5z"/>',
    "pause": '<rect x="6" y="5" width="4" height="14" rx="1.2"/><rect x="14" y="5" width="4" height="14" rx="1.2"/>',
}


def icon(name: str, color: str = "#e6e1ff", size: int = 20) -> QIcon:
    from PySide6.QtSvg import QSvgRenderer

    if name in FILLED:
        body = f'<g fill="{color}">{FILLED[name]}</g>'
    else:
        body = (f'<g fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round" '
                f'stroke-linejoin="round">{ICONS[name]}</g>')
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">{body}</svg>'
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(svg.encode("utf-8"))).render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


def button(text: str, name: str | None = None, icon_name: str | None = None, color: str = "#e6e1ff",
           kind: str | None = None, tip: str | None = None) -> QPushButton:
    b = QPushButton(text)
    if kind:
        b.setObjectName(kind)
    if icon_name:
        ink = {"primary": "#ffffff", "amber": theme.AMBER_INK, "ghost": theme.VIOLET_SOFT}.get(kind or "", color)
        b.setIcon(icon(icon_name, ink, 18))
        b.setIconSize(QSize(18, 18))
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.PointingHandCursor)
    b.setMinimumHeight(40)
    return b


def label(text: str, name: str | None = None, wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    return lab


class Avatar(QLabel):
    def __init__(self, text: str, color: str, size: int = 36, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignCenter)
        self.set(text, color)

    def set(self, text: str, color: str) -> None:
        size = self.width()
        self.setText(text[:2].upper())
        self.setStyleSheet(
            f"background:{color}; color:{theme.ink_for(color)}; border-radius:{size // 2}px;"
            f"font-weight:700; font-size:{max(9, size // 3)}px;"
        )


class Card(QFrame):
    clicked = Signal()

    def __init__(self, parent=None, clickable: bool = False):
        super().__init__(parent)
        self.setObjectName("card")
        if clickable:
            self.setCursor(Qt.PointingHandCursor)
        self._clickable = clickable

    def mouseReleaseEvent(self, event):
        if self._clickable and event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class DropZone(QFrame):
    """Grande zone où glisser un ou plusieurs enregistrements."""

    files_dropped = Signal(list)
    browse = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("dropZone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(260)
        self.setCursor(Qt.PointingHandCursor)
        ico = QLabel()
        ico.setPixmap(icon("upload", theme.VIOLET_SOFT, 36).pixmap(36, 36))
        ico.setFixedSize(76, 76)
        ico.setAlignment(Qt.AlignCenter)
        ico.setStyleSheet("background:#221a45; border-radius:22px;")
        title = label("Glisse un enregistrement ici", "h3")
        title.setAlignment(Qt.AlignCenter)
        sub = label("mp3, wav, m4a, ogg, flac, mp4, mov… — plusieurs fichiers à la fois pour la file de nuit", "muted", True)
        sub.setAlignment(Qt.AlignCenter)
        self.pick = button("Choisir un enregistrement", icon_name="plus", kind="primary")
        self.pick.clicked.connect(self.browse)
        col = QVBoxLayout(self)
        col.setContentsMargins(32, 28, 32, 28)
        col.setSpacing(12)
        col.addStretch()
        col.addWidget(ico, 0, Qt.AlignHCenter)
        col.addWidget(title)
        col.addWidget(sub)
        col.addSpacing(6)
        col.addWidget(self.pick, 0, Qt.AlignHCenter)
        col.addStretch()

    def _hover(self, on: bool):
        self.setProperty("hover", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._hover(True)

    def dragLeaveEvent(self, event):
        self._hover(False)

    def dropEvent(self, event):
        self._hover(False)
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.files_dropped.emit(paths)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.browse.emit()


class Segmented(QWidget):
    """Rangée de boutons dont un seul est choisi."""

    changed = Signal(object)

    def __init__(self, options: list[tuple[str, object]], current=None, card: bool = False, parent=None):
        super().__init__(parent)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.values = {}
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        for i, (text, value) in enumerate(options):
            b = QPushButton(text)
            b.setObjectName("choiceCard" if card else "seg")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setMinimumHeight(64 if card else 44)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            self.group.addButton(b, i)
            self.values[i] = value
            row.addWidget(b)
            if value == current:
                b.setChecked(True)
        if self.group.checkedId() < 0 and options:
            self.group.button(0).setChecked(True)
        self.group.idClicked.connect(lambda i: self.changed.emit(self.values[i]))

    def value(self):
        return self.values.get(self.group.checkedId())

    def set_value(self, value) -> None:
        for i, v in self.values.items():
            if v == value:
                self.group.button(i).setChecked(True)


class ShareBar(QWidget):
    """Barre de part de temps de parole."""

    def __init__(self, ratio: float, color: str, parent=None):
        super().__init__(parent)
        self.ratio, self.color = max(0.0, min(1.0, ratio)), color
        self.setFixedHeight(6)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.LINE))
        p.drawRoundedRect(QRectF(0, 0, self.width(), 6), 3, 3)
        p.setBrush(QColor(self.color))
        p.drawRoundedRect(QRectF(0, 0, max(6.0, self.width() * self.ratio), 6), 3, 3)


class Waveform(QWidget):
    """Forme d'onde colorée selon l'intervenant ; clic = aller à ce moment ; glisser =
    choisir un passage ; clic droit = menu. Les passages atténués sont marqués en ambre."""

    seek = Signal(float)
    selected = Signal(float, float)
    context = Signal(float, object)  # temps, position écran

    def __init__(self, parent=None):
        super().__init__(parent)
        self.peaks = None
        self.duration = 0.0
        self.position = 0.0
        self.colors_at = None  # fonction temps -> couleur
        self.zones: list = []
        self._drag: tuple[float, float] | None = None
        self._press_x: float | None = None
        self.setMinimumHeight(56)
        self.setToolTip("Clic : écouter à partir d'ici · glisser : choisir un passage (toux, bruit…) · clic droit : menu")
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_data(self, peaks, duration: float, colors_at) -> None:
        self.peaks, self.duration, self.colors_at = peaks, duration, colors_at
        self.update()

    def set_position(self, seconds: float) -> None:
        self.position = seconds
        self.update()

    def set_zones(self, zones) -> None:
        self.zones = list(zones or [])
        self.update()

    def _time(self, x: float) -> float:
        return max(0.0, min(1.0, x / max(1, self.width()))) * self.duration

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        bar_w, gap = 3.0, 2.0
        count = max(1, int(w // (bar_w + gap)))
        played_x = (self.position / self.duration * w) if self.duration else 0
        p.setPen(Qt.NoPen)
        for i in range(count):
            x = i * (bar_w + gap)
            t = (i + 0.5) / count * self.duration if self.duration else 0
            if self.peaks is not None and len(self.peaks):
                j = min(len(self.peaks) - 1, int(i / count * len(self.peaks)))
                amp = float(self.peaks[j])
            else:
                amp = 0.15
            bar_h = max(4.0, amp * (h - 6))
            color = QColor(self.colors_at(t) if self.colors_at else theme.VIOLET_SOFT)
            if x > played_x:
                color.setAlpha(80)
            p.setBrush(color)
            p.drawRoundedRect(QRectF(x, (h - bar_h) / 2, bar_w, bar_h), 1.5, 1.5)
        if self.duration:
            for a, b in self.zones:  # passages atténués à la main
                x0, x1 = a / self.duration * w, b / self.duration * w
                zone = QColor(theme.AMBER)
                zone.setAlpha(70)
                p.setBrush(zone)
                p.drawRoundedRect(QRectF(x0, 0, max(3.0, x1 - x0), h), 2, 2)
            if self._drag:
                a, b = sorted(self._drag)
                sel = QColor(theme.VIOLET_SOFT)
                sel.setAlpha(60)
                p.setBrush(sel)
                p.drawRect(QRectF(a / self.duration * w, 0, max(2.0, (b - a) / self.duration * w), h))
            p.setBrush(QColor("#ffffff"))
            p.drawRoundedRect(QRectF(played_x - 1, 2, 2, h - 4), 1, 1)

    def mousePressEvent(self, event):
        if not self.duration:
            return
        if event.button() == Qt.LeftButton:
            self._press_x = event.position().x()
            self._drag = None
        elif event.button() == Qt.RightButton:
            self.context.emit(self._time(event.position().x()), event.globalPosition().toPoint())

    def mouseMoveEvent(self, event):
        if self._press_x is not None and abs(event.position().x() - self._press_x) > 4:
            self._drag = (self._time(self._press_x), self._time(event.position().x()))
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self._press_x is None:
            return
        if self._drag:
            a, b = sorted(self._drag)
            self._drag = None
            self.update()
            self.selected.emit(a, b)
        else:
            self.seek.emit(self._time(self._press_x))
        self._press_x = None
