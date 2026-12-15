"""Lecteur audio : lecture, sauts, vitesse, forme d'onde colorée et voix renforcée."""
from __future__ import annotations

from PySide6.QtCore import QSize, QUrl, Qt, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QToolButton

from ..model import format_time
from . import theme
from .widgets import Waveform, icon

SKIP_SECONDS = 3.0
REWIND_ON_RESUME = 1.0


class PlayerBar(QFrame):
    position_changed = Signal(float)  # secondes
    enhance_toggled = Signal(bool)
    cleaning_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("playerBar")
        self.setFixedHeight(100)
        self.player = QMediaPlayer(self)
        try:  # ralenti sans voix grave (Qt 6.10 et plus, selon la plateforme)
            self.player.setPitchCompensation(True)
        except AttributeError:
            pass
        self.output = QAudioOutput(self)
        self.player.setAudioOutput(self.output)
        self._duration = 0.0
        self._pending_seek: float | None = None
        self._resume_after_load = False

        self.back_btn = self._tool("rewind", f"Reculer de {SKIP_SECONDS:g} s (F1)", lambda: self.skip(-SKIP_SECONDS), 44)
        self.play_btn = self._tool("play", "Lecture / pause (Échap)", self.toggle, 58)
        self.play_btn.setObjectName("play")
        self.play_btn.setIcon(icon("play", theme.BG, 22))
        self.fwd_btn = self._tool("forward", f"Avancer de {SKIP_SECONDS:g} s (F2)", lambda: self.skip(SKIP_SECONDS), 44)

        self.time_label = QLabel("00:00:00")
        self.time_label.setObjectName("mono")
        self.time_label.setStyleSheet(f"color:{theme.TEXT};")
        self.total_label = QLabel("00:00:00")
        self.total_label.setObjectName("mono")
        self.wave = Waveform()
        self.wave.seek.connect(self.seek)

        self.speed = QComboBox()
        for rate in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
            self.speed.addItem(f"× {rate:g}".replace(".", ","), rate)
        self.speed.setCurrentIndex(2)
        self.speed.setToolTip("Vitesse de lecture")
        self.speed.setFixedWidth(84)
        self.speed.currentIndexChanged.connect(lambda: self.player.setPlaybackRate(self.speed.currentData()))

        self.enhance = QCheckBox("Audio nettoyé")
        self.enhance.setToolTip("Bascule entre l'original et la version nettoyée (même position) : "
                                "comparaison avant / après. L'original n'est jamais modifié.")
        self.enhance.toggled.connect(self.enhance_toggled)
        self.clean_btn = self._tool("sparkle", "Nettoyage audio : bruits, toux, souffle, volume…", self.cleaning_requested.emit, 44)
        self.follow = QCheckBox("Suivre la lecture")
        self.follow.setChecked(True)

        row = QHBoxLayout(self)
        row.setContentsMargins(24, 0, 24, 0)
        row.setSpacing(16)
        for w in (self.back_btn, self.play_btn, self.fwd_btn):
            row.addWidget(w)
        row.addWidget(self.time_label)
        row.addWidget(self.wave, 1)
        row.addWidget(self.total_label)
        row.addWidget(self.speed)
        row.addWidget(self.clean_btn)
        row.addWidget(self.enhance)
        row.addWidget(self.follow)

        self.player.durationChanged.connect(self._on_duration)
        self.player.positionChanged.connect(self._on_position)
        self.player.playbackStateChanged.connect(self._on_state)
        self.player.mediaStatusChanged.connect(self._on_status)

    def _tool(self, name, tip, slot, size):
        b = QToolButton()
        b.setIcon(icon(name, theme.TEXT, 20))
        b.setIconSize(QSize(20, 20))
        b.setToolTip(tip)
        b.setFixedSize(size, size)
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(slot)
        return b

    # ----- commandes -----
    def load(self, path: str, keep_position: bool = False) -> None:
        if keep_position:
            self._pending_seek = self.position()
            self._resume_after_load = self.is_playing()
        else:
            self._pending_seek, self._resume_after_load = None, False
        self.player.setSource(QUrl.fromLocalFile(path))

    def _on_status(self, status):
        if status in (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia) and self._pending_seek is not None:
            self.seek(self._pending_seek)
            self._pending_seek = None
            if self._resume_after_load:
                self.player.play()

    def toggle(self) -> None:
        if self.is_playing():
            self.player.pause()
        else:
            # À la reprise, on réentend la fin de la phrase : pratique pour corriger.
            if self.player.position() > 0:
                self.seek(self.position() - REWIND_ON_RESUME)
            self.player.play()

    def play_from(self, seconds: float) -> None:
        self.seek(seconds)
        self.player.play()

    def pause(self) -> None:
        self.player.pause()

    def skip(self, delta: float) -> None:
        self.seek(self.position() + delta)

    def seek(self, seconds: float) -> None:
        self.player.setPosition(int(max(0.0, seconds) * 1000))

    def position(self) -> float:
        return self.player.position() / 1000

    def is_playing(self) -> bool:
        return self.player.playbackState() == QMediaPlayer.PlayingState

    # ----- affichage -----
    def _on_duration(self, ms: int):
        if ms > 0:
            self._duration = ms / 1000
            self.total_label.setText(format_time(self._duration))
            if not self.wave.duration:
                self.wave.duration = self._duration

    def _on_position(self, ms: int):
        self.time_label.setText(format_time(ms / 1000))
        self.wave.set_position(ms / 1000)
        self.position_changed.emit(ms / 1000)

    def _on_state(self, state):
        self.play_btn.setIcon(icon("pause" if state == QMediaPlayer.PlayingState else "play", theme.BG, 22))
