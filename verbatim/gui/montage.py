"""Fenêtre « Montage audio » : une timeline à pistes, comme dans un logiciel de montage.

* Piste V1 « Voix » : l'entretien. Pour chaque intervenant : garder, rendre muet, couper.
* Pistes A1, A2… : musiques ou bruitages. On fait glisser un clip pour le placer, on tire ses
  bords pour le raccourcir ; volume, fondus, boucle et baisse automatique sous la voix se
  règlent à droite (l'« inspecteur »).
* Écouter : le montage est rendu dans un fichier temporaire puis joué ici.
* Exporter : WAV ou MP3. Les fichiers d'origine ne sont jamais modifiés."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QScrollArea, QSlider, QStackedWidget, QVBoxLayout, QWidget,
)

from .. import engine
from .. import montage as M
from ..model import format_time
from . import theme
from .dialogs import _dialog_frame
from .nettoyage import Progression, Tache
from .widgets import button, icon, label

RULER = 28
ROW = 62
HEADER_W = 236
SNAP_PX = 8
AUDIO_FILTER = "Audio (*.mp3 *.wav *.m4a *.aac *.flac *.ogg *.opus *.wma *.aif *.aiff);;Tous les fichiers (*)"
PISTE_COULEURS = ["#95B3A6", "#D9A7A0", "#C97A63", "#C9B37A", "#9FB0C8"]


def _couleur_piste(i: int) -> str:
    return PISTE_COULEURS[i % len(PISTE_COULEURS)]


def _montages_dir() -> Path:
    d = engine.data_dir() / "montages"
    d.mkdir(parents=True, exist_ok=True)
    return d


class Timeline(QWidget):
    """Dessin et manipulation de la timeline (temps du montage)."""

    seek = Signal(float)
    selected = Signal(str, str)   # (piste, clip) : identifiants, "" si rien
    edited = Signal()
    zoom_requested = Signal(int)

    def __init__(self, dialog: "MontageDialog"):
        super().__init__()
        self.d = dialog
        self.pps = 8.0                 # pixels par seconde
        self.playhead = 0.0
        self.sel_piste = ""
        self.sel_clip = ""
        self._drag = None
        self._vis = (0, 10 ** 9)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("Timeline du montage")

    # ----- géométrie -----
    def duree_totale(self) -> float:
        d = self.d.plan.duree
        for p in self.d.montage.pistes:
            for c in p.clips:
                d = max(d, c.debut + self.d.longueur(c))
        return d

    def relayout(self) -> None:
        h = RULER + ROW * (1 + len(self.d.montage.pistes))
        w = int(max(600, (self.duree_totale() + 20) * self.pps))
        self.setFixedSize(w, h)
        self.update()

    def x(self, t: float) -> float:
        return t * self.pps

    def t(self, x: float) -> float:
        return max(0.0, x / self.pps)

    def row_rect(self, row: int) -> QRectF:
        return QRectF(0, RULER + row * ROW, self.width(), ROW)

    def clip_rect(self, row: int, clip: M.Clip) -> QRectF:
        r = self.row_rect(row)
        return QRectF(self.x(clip.debut), r.top() + 6, max(4.0, self.x(self.d.longueur(clip))), ROW - 12)

    def hit(self, pos: QPointF):
        row = int((pos.y() - RULER) // ROW) - 1
        if 0 <= row < len(self.d.montage.pistes):
            piste = self.d.montage.pistes[row]
            for clip in reversed(piste.clips):
                r = self.clip_rect(row + 1, clip)
                if r.adjusted(-3, 0, 3, 0).contains(pos):
                    if pos.x() <= r.left() + 7:
                        zone = "gauche"
                    elif pos.x() >= r.right() - 7:
                        zone = "droite"
                    else:
                        zone = "corps"
                    return piste, clip, zone
            return piste, None, None
        return None, None, None

    # ----- dessin -----
    def paintEvent(self, e):
        self._vis = (e.rect().left() - 4, e.rect().right() + 4)
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        qp.fillRect(self.rect(), QColor(theme.SURFACE))
        self._ruler(qp)
        for i in range(1 + len(self.d.montage.pistes)):
            r = self.row_rect(i)
            qp.fillRect(r, QColor(theme.CARD if i % 2 == 0 else "#0F1014"))
            qp.setPen(QPen(QColor(theme.LINE), 1))
            qp.drawLine(r.bottomLeft(), r.bottomRight())
        self._voix(qp)
        for i, piste in enumerate(self.d.montage.pistes):
            for clip in piste.clips:
                self._clip(qp, i + 1, piste, i, clip)
        x = self.x(self.playhead)
        qp.setPen(QPen(QColor(theme.AMBER), 2))
        qp.drawLine(QPointF(x, 0), QPointF(x, self.height()))
        path = QPainterPath()
        path.moveTo(x - 6, 0)
        path.lineTo(x + 6, 0)
        path.lineTo(x, 9)
        path.closeSubpath()
        qp.fillPath(path, QColor(theme.AMBER))
        qp.end()

    def _ruler(self, qp: QPainter):
        qp.fillRect(QRectF(0, 0, self.width(), RULER), QColor(theme.BG))
        step = next(s for s in (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800) if s * self.pps >= 70)
        qp.setFont(QFont(theme.MONO_FONT, 8))
        t = max(0.0, (self._vis[0] / self.pps) // step * step)
        while self.x(t) < min(self.width(), self._vis[1] + 80):
            x = self.x(t)
            qp.setPen(QPen(QColor(theme.LINE_STRONG), 1))
            qp.drawLine(QPointF(x, RULER - 8), QPointF(x, RULER))
            qp.setPen(QColor(theme.FAINT))
            qp.drawText(QPointF(x + 4, RULER - 11), format_time(t))
            sub = step / 5
            for k in range(1, 5):
                xs = self.x(t + k * sub)
                qp.setPen(QPen(QColor(theme.LINE), 1))
                qp.drawLine(QPointF(xs, RULER - 4), QPointF(xs, RULER))
            t += step

    def _voix(self, qp: QPainter):
        p, pl, m = self.d.project, self.d.plan, self.d.montage
        r = self.row_rect(0)
        for t in p.turns:
            action = m.action(t.speaker)
            if action == M.COUPER:
                continue
            a, b = pl.vers_montage(t.start), pl.vers_montage(t.end)
            if b <= a:
                continue
            rect = QRectF(self.x(a), r.top() + 10, max(2.0, self.x(b) - self.x(a)), ROW - 20)
            color = QColor(p.speaker_color(t.speaker))
            if action == M.MUET:
                color = QColor(theme.FAINT)
                color.setAlpha(70)
                qp.fillRect(rect, color)
                qp.setPen(QPen(QColor(theme.FAINT), 1, Qt.DashLine))
                qp.drawRect(rect)
            else:
                color.setAlpha(170)
                qp.fillRect(rect, color)
        # repères des coupes
        qp.setPen(QPen(QColor("#F2D9DD"), 2))
        for a, _ in pl.coupes:
            x = self.x(pl.vers_montage(a))
            qp.drawLine(QPointF(x, r.top() + 4), QPointF(x, r.bottom() - 4))

    def _clip(self, qp: QPainter, row: int, piste: M.Piste, index: int, clip: M.Clip):
        rect = self.clip_rect(row, clip)
        base = QColor(_couleur_piste(index))
        missing = clip.fichier not in self.d.sons
        selected = clip.id == self.sel_clip
        fill = QColor("#6E3B49") if missing else QColor(base)
        fill.setAlpha(60 if piste.muet else 95)
        path = QPainterPath()
        path.addRoundedRect(rect, 2, 2)
        qp.fillPath(path, fill)
        # forme d'onde
        peaks = self.d.peaks.get(clip.fichier)
        if peaks is not None and len(peaks):
            wave = QColor(base)
            wave.setAlpha(110 if piste.muet else 200)
            qp.setPen(QPen(wave, 1))
            mid = rect.center().y()
            half = rect.height() / 2 - 8
            utile = max(1e-6, len(peaks) / 50 - clip.entree)
            x0, x1 = int(max(rect.left(), self._vis[0], 0)), int(min(rect.right(), self._vis[1]))
            for x in range(x0, x1, 2):
                tl = (x - rect.left()) / self.pps
                tf = clip.entree + (tl % utile if clip.boucle else min(tl, utile))
                k = int(tf * 50)
                if 0 <= k < len(peaks):
                    h = peaks[k] * half
                    qp.drawLine(QPointF(x, mid - h), QPointF(x, mid + h))
            if clip.boucle:  # repères de répétition
                qp.setPen(QPen(QColor(theme.TEXT_SOFT), 1, Qt.DotLine))
                k = 1
                while clip.debut + k * utile < clip.debut + self.d.longueur(clip):
                    xb = self.x(clip.debut + k * utile)
                    qp.drawLine(QPointF(xb, rect.top() + 2), QPointF(xb, rect.bottom() - 2))
                    k += 1
        # fondus
        qp.setPen(QPen(QColor(theme.TEXT), 1))
        if clip.fondu_entree > 0:
            qp.drawLine(QPointF(rect.left(), rect.bottom() - 2),
                        QPointF(min(rect.right(), rect.left() + self.x(clip.fondu_entree)), rect.top() + 2))
        if clip.fondu_sortie > 0:
            qp.drawLine(QPointF(max(rect.left(), rect.right() - self.x(clip.fondu_sortie)), rect.top() + 2),
                        QPointF(rect.right(), rect.bottom() - 2))
        qp.setPen(QPen(QColor(theme.TEXT) if selected else QColor(base), 2 if selected else 1))
        qp.drawPath(path)
        qp.setPen(QColor(theme.TEXT))
        qp.setFont(QFont(theme.BODY_FONT, 8, QFont.DemiBold))
        name = Path(clip.fichier).name + ("  (introuvable)" if missing else "") + ("  ⟳" if clip.boucle else "")
        qp.drawText(rect.adjusted(8, 3, -8, 0), Qt.AlignLeft | Qt.AlignTop, name)

    # ----- souris -----
    def _snap(self, t: float, ignore: str) -> float:
        cibles = [0.0, self.playhead, self.d.plan.duree]
        for p in self.d.montage.pistes:
            for c in p.clips:
                if c.id != ignore:
                    cibles += [c.debut, c.debut + self.d.longueur(c)]
        best = min(cibles, key=lambda c: abs(c - t))
        return best if abs(self.x(best) - self.x(t)) <= SNAP_PX else t

    def mousePressEvent(self, e):
        self.setFocus()
        pos = e.position()
        piste, clip, zone = self.hit(pos)
        if clip is not None and e.button() == Qt.LeftButton:
            self.sel_piste, self.sel_clip = piste.id, clip.id
            self.selected.emit(piste.id, clip.id)
            self._drag = {"clip": clip, "zone": zone, "x": pos.x(), "debut": clip.debut, "entree": clip.entree,
                          "duree": clip.duree, "long": self.d.longueur(clip), "moved": False}
            self.update()
            return
        if piste is not None:
            self.sel_piste, self.sel_clip = piste.id, ""
            self.selected.emit(piste.id, "")
        self.playhead = self.t(pos.x())
        self.seek.emit(self.playhead)
        self._drag = {"zone": "tete"}
        self.update()

    def mouseMoveEvent(self, e):
        pos = e.position()
        d = self._drag
        if not d:
            _, clip, zone = self.hit(pos)
            self.setCursor(Qt.SizeHorCursor if zone in ("gauche", "droite") else
                           Qt.OpenHandCursor if zone == "corps" else Qt.ArrowCursor)
            return
        if d["zone"] == "tete":
            self.playhead = self.t(pos.x())
            self.seek.emit(self.playhead)
            self.update()
            return
        clip: M.Clip = d["clip"]
        dt = (pos.x() - d["x"]) / self.pps
        if abs(pos.x() - d["x"]) >= 2:
            d["moved"] = True
        utile = max(0.0, self.d.duree_fichier(clip) - d["entree"])
        if d["zone"] == "corps":
            debut = max(0.0, d["debut"] + dt)
            fin = debut + d["long"]
            snapped = self._snap(debut, clip.id)
            if snapped == debut:
                snapped = self._snap(fin, clip.id) - d["long"]
            clip.debut = max(0.0, snapped)
        elif d["zone"] == "gauche":
            dt = max(dt, -d["debut"], -d["entree"])
            dt = min(dt, d["long"] - 0.2)
            nouveau = self._snap(d["debut"] + dt, clip.id)
            dt = nouveau - d["debut"]
            clip.debut = d["debut"] + dt
            clip.entree = max(0.0, d["entree"] + dt)
            clip.duree = d["long"] - dt
        else:
            long = max(0.2, d["long"] + dt)
            fin = self._snap(clip.debut + long, clip.id)
            long = max(0.2, fin - clip.debut)
            if not clip.boucle:
                long = min(long, utile)
            clip.duree = long
        self.relayout()
        self.d.clip_moved()

    def mouseReleaseEvent(self, e):
        d, self._drag = self._drag, None
        if d and d.get("moved"):
            self.edited.emit()

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.zoom_requested.emit(1 if e.angleDelta().y() > 0 else -1)
            e.accept()
        else:
            e.ignore()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.sel_clip:
            self.d.remove_clip()
        elif e.key() == Qt.Key_Space:
            self.d.toggle_play()
        else:
            super().keyPressEvent(e)


class PisteHeader(QFrame):
    """En-tête d'une piste, à gauche de la timeline (nom, muet, supprimer)."""

    def __init__(self, dialog: "MontageDialog", piste: M.Piste | None, index: int):
        super().__init__()
        self.setFixedHeight(ROW)
        self.setStyleSheet(f"background:{theme.CARD if index % 2 == 0 else '#0F1014'}; "
                           f"border-bottom:1px solid {theme.LINE};")
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 4, 6, 4)
        row.setSpacing(4)
        if piste is None:
            tag = QLabel("V1")
            tag.setFixedSize(30, 22)
            tag.setAlignment(Qt.AlignCenter)
            tag.setStyleSheet(f"color:{theme.TEXT}; background:{theme.PRUNE}; border-radius:2px; font-weight:600;")
            row.addWidget(tag)
            row.addWidget(label("Voix", "h3"), 1)
            return
        color = _couleur_piste(index - 1)
        tag = QLabel(f"A{index}")
        tag.setFixedSize(30, 22)
        tag.setAlignment(Qt.AlignCenter)
        tag.setStyleSheet(f"color:{theme.BG}; background:{color}; border-radius:2px; font-weight:600;")
        row.addWidget(tag)
        name = QLineEdit(piste.nom)
        name.setToolTip("Nom de la piste")
        name.setMinimumWidth(90)
        name.setStyleSheet("background:transparent; border:1px solid transparent; font-weight:600; padding:0 2px;")
        name.editingFinished.connect(lambda: dialog.rename_piste(piste, name.text()))
        row.addWidget(name, 1)
        mute = QPushButton("M")
        mute.setCheckable(True)
        mute.setChecked(piste.muet)
        mute.setFixedSize(26, 26)
        mute.setToolTip("Rendre la piste muette")
        mute.setAccessibleName(f"Muet {piste.nom}")
        mute.setStyleSheet(f"QPushButton{{border-radius:2px; font-weight:700; color:{theme.TEXT}; "
                           f"background:{theme.RAISED}; border:1px solid {theme.LINE_STRONG}; padding:0;}} "
                           f"QPushButton:checked{{background:{theme.AMBER}; color:{theme.AMBER_INK};}}")
        mute.toggled.connect(lambda on: dialog.mute_piste(piste, on))
        row.addWidget(mute)
        add = QPushButton()
        add.setObjectName("tinyAction")
        add.setFixedSize(26, 26)
        add.setIcon(icon("plus", theme.TEXT_SOFT, 16))
        add.setToolTip("Ajouter un clip sur cette piste (à la tête de lecture)")
        add.clicked.connect(lambda: dialog.add_clip(piste))
        row.addWidget(add)
        rm = QPushButton()
        rm.setObjectName("tinyAction")
        rm.setFixedSize(26, 26)
        rm.setIcon(icon("trash", theme.TEXT_SOFT, 16))
        rm.setToolTip("Supprimer la piste du montage (le fichier reste sur l'ordinateur)")
        rm.clicked.connect(lambda: dialog.remove_piste(piste))
        row.addWidget(rm)


def _spin(minimum, maximum, step, suffix, decimals=1) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(minimum, maximum)
    s.setSingleStep(step)
    s.setDecimals(decimals)
    s.setSuffix(suffix)
    s.setKeyboardTracking(False)
    return s


class MontageDialog(QDialog):
    def __init__(self, window, project):
        super().__init__(window)
        self.window = window
        self.project = project
        self.montage = M.Montage.from_dict(project.montage)
        for sid in list(self.montage.actions):
            if sid not in project.speaker_ids():
                del self.montage.actions[sid]
        self.sons: dict[str, np.ndarray] = {}
        self.peaks: dict[str, np.ndarray] = {}
        self.task: Tache | None = None
        self.rendu: tuple[str, str] | None = None   # (signature, fichier)
        self._after_render = None
        self.duree_source = project.duration or 0.0
        self.plan = M.plan(project.turns, self.montage, self.duree_source)
        self.setMinimumSize(1100, 640)
        self.resize(1280, 760)

        layout = _dialog_frame(self, "Montage audio", "Garde, rends muet ou coupe chaque intervenant, ajoute des "
                               "musiques sur des pistes et place-les sur la timeline. Les fichiers d'origine ne "
                               "sont jamais modifiés : le montage s'écoute ici et s'exporte en WAV ou MP3.", "wave")

        # --- intervenants ---
        top = QHBoxLayout()
        top.setSpacing(14)
        self.combos: dict[str, QComboBox] = {}
        for sid in project.speaker_ids():
            box = QFrame()
            box.setObjectName("card")
            h = QHBoxLayout(box)
            h.setContentsMargins(10, 6, 10, 6)
            dot = QLabel("●")
            dot.setStyleSheet(f"color:{project.speaker_color(sid)}; font-size:14pt;")
            h.addWidget(dot)
            h.addWidget(label(project.speaker_name(sid), "h3"))
            combo = QComboBox()
            for key, text in M.ACTIONS.items():
                combo.addItem(text, key)
            combo.setCurrentIndex(list(M.ACTIONS).index(self.montage.action(sid)))
            combo.setAccessibleName(f"Action pour {project.speaker_name(sid)}")
            combo.setToolTip("Garder : inchangé · Rendre muet : silence, même durée · Couper : ses passages sont "
                             "retirés et l'audio raccourcit")
            combo.currentIndexChanged.connect(lambda _=0, s=sid, c=combo: self.set_action(s, c.currentData()))
            h.addWidget(combo)
            self.combos[sid] = combo
            top.addWidget(box)
        top.addStretch()
        self.clean = QCheckBox("Voix : audio nettoyé")
        self.clean.setToolTip("Utiliser la version nettoyée de l'enregistrement (si le nettoyage a été fait)")
        self.clean.setEnabled(bool(window.cleaned_path()))
        self.clean.setChecked(self.montage.voix_nettoyee and self.clean.isEnabled())
        self.clean.toggled.connect(self._toggle_clean)
        top.addWidget(self.clean)
        top.addWidget(label("Volume voix", "muted"))
        self.voix_db = _spin(-24, 12, 1, " dB", 0)
        self.voix_db.setValue(self.montage.voix_db)
        self.voix_db.valueChanged.connect(self._voix_volume)
        top.addWidget(self.voix_db)
        layout.addLayout(top)

        # --- timeline + inspecteur ---
        mid = QHBoxLayout()
        mid.setSpacing(12)
        tl_frame = QFrame()
        tl_frame.setObjectName("card")
        tl_row = QHBoxLayout(tl_frame)
        tl_row.setContentsMargins(0, 0, 0, 0)
        tl_row.setSpacing(0)
        self.headers = QWidget()
        self.headers.setFixedWidth(HEADER_W)
        self.headers_col = QVBoxLayout(self.headers)
        self.headers_col.setContentsMargins(0, 0, 0, 0)
        self.headers_col.setSpacing(0)
        self.timeline = Timeline(self)
        self.timeline.seek.connect(self._seek)
        self.timeline.selected.connect(self._select)
        self.timeline.edited.connect(self.changed)
        self.timeline.zoom_requested.connect(lambda d: self.zoom.setValue(self.zoom.value() + d * 2))
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.timeline)
        self.scroll.setWidgetResizable(False)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        left = QScrollArea()
        left.setWidget(self.headers)
        left.setWidgetResizable(True)
        left.setFrameShape(QFrame.NoFrame)
        left.setFixedWidth(HEADER_W)
        left.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        left.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.left_scroll = left
        self.scroll.verticalScrollBar().valueChanged.connect(left.verticalScrollBar().setValue)
        tl_row.addWidget(left)
        tl_row.addWidget(self.scroll, 1)
        mid.addWidget(tl_frame, 1)
        mid.addWidget(self._inspecteur())
        layout.addLayout(mid, 1)

        # --- barre de transport ---
        self.progress = Progression()
        self.progress.hide()
        self.progress.annuler.connect(lambda: self.task and self.task.stop.set())  # tâche en cours
        layout.addWidget(self.progress)
        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.play_btn = button("Écouter", icon_name="play", kind="primary")
        self.play_btn.setToolTip("Espace : lecture / pause (dans la timeline)")
        self.play_btn.clicked.connect(self.toggle_play)
        bar.addWidget(self.play_btn)
        self.time_lbl = label("0:00 / 0:00", "mono")
        bar.addWidget(self.time_lbl)
        self.stale = label("", "muted")
        bar.addWidget(self.stale)
        bar.addStretch()
        bar.addWidget(label("Zoom", "muted"))
        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setRange(1, 60)
        self.zoom.setFixedWidth(110)
        self.zoom.setAccessibleName("Zoom de la timeline")
        self.zoom.valueChanged.connect(self._zoom)
        bar.addWidget(self.zoom)
        ia = button("Musique IA…", icon_name="sparkle")
        ia.setToolTip("Une IA compose une musique de fond sans paroles, sur cet ordinateur (Stable Audio 3)")
        ia.clicked.connect(self.creer_musique)
        bar.addWidget(ia)
        add = button("Ajouter un son…", icon_name="plus")
        add.setToolTip("Musique de fond, bruitage… sur une nouvelle piste")
        add.clicked.connect(self.add_piste)
        bar.addWidget(add)
        self.export_btn = button("Exporter…", icon_name="download", kind="amber")
        self.export_btn.setToolTip("Exporter le montage en MP3 ou en WAV")
        self.export_btn.clicked.connect(self.export)
        bar.addWidget(self.export_btn)
        close = button("Fermer", kind="ghost")
        close.clicked.connect(self.accept)
        bar.addWidget(close)
        for b in (self.play_btn, ia, add, self.export_btn, close):   # jamais de texte coupé
            b.setMinimumWidth(b.sizeHint().width() + 8)
        layout.addLayout(bar)

        self.player = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.player.setAudioOutput(self.output)
        self.player.positionChanged.connect(self._position)
        self.player.playbackStateChanged.connect(self._play_state)

        # zoom initial : tout l'entretien dans la largeur visible
        visible = 1280 - HEADER_W - 320
        pps = max(0.5, visible / max(30.0, self.plan.duree + 10))
        self.zoom.blockSignals(True)
        self.zoom.setValue(self._zoom_value(pps))
        self.zoom.blockSignals(False)
        self.timeline.pps = self._pps(self.zoom.value())
        self._load_sons()
        self.rebuild()

    # ------------------------------------------------------------ outils
    @staticmethod
    def _pps(v: int) -> float:
        return float(0.5 * (1.12 ** v))

    def _zoom_value(self, pps: float) -> int:
        return int(max(1, min(60, round(np.log(pps / 0.5) / np.log(1.12)))))

    def duree_fichier(self, clip: M.Clip) -> float:
        son = self.sons.get(clip.fichier)
        return len(son) / M.SR if son is not None else max(1.0, clip.duree or 10.0)

    def longueur(self, clip: M.Clip) -> float:
        return M.longueur(clip, self.duree_fichier(clip), self.plan.duree)

    def source(self) -> str:
        if self.montage.voix_nettoyee and self.window.cleaned_path():
            return self.window.cleaned_path()
        return self.project.audio_path

    # ------------------------------------------------------------ inspecteur
    def _inspecteur(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("card")
        panel.setFixedWidth(300)
        col = QVBoxLayout(panel)
        col.setContentsMargins(16, 14, 16, 14)
        col.setSpacing(8)
        self.inspect = QStackedWidget()
        empty = QWidget()
        e = QVBoxLayout(empty)
        e.addWidget(label("INSPECTEUR", "section"))
        e.addWidget(label("Ajoute une piste audio, puis clique sur un clip pour régler son volume, ses fondus, "
                          "sa boucle et la baisse automatique sous la voix.\n\nGlisse un clip pour le déplacer, "
                          "tire ses bords pour le raccourcir. Ctrl + molette : zoom. Suppr : retirer le clip.",
                          "muted", True))
        e.addStretch()
        self.inspect.addWidget(empty)

        page = QWidget()
        c = QVBoxLayout(page)
        c.setContentsMargins(0, 0, 0, 0)
        c.setSpacing(6)
        c.addWidget(label("CLIP", "section"))
        self.i_name = label("", "h3", True)
        c.addWidget(self.i_name)
        self.i_debut = _spin(0, 36000, 0.5, " s")
        self.i_debut.setAccessibleName("Début du clip")
        self.i_volume = _spin(-40, 12, 1, " dB", 0)
        self.i_volume.setAccessibleName("Volume du clip")
        self.i_fin = _spin(0, 60, 0.5, " s")
        self.i_fout = _spin(0, 60, 0.5, " s")
        self.i_boucle = QCheckBox("Répéter en boucle")
        self.i_jusqua = QCheckBox("Jusqu'à la fin du montage")
        for text, w in (("Début sur la timeline", self.i_debut), ("Volume du clip", self.i_volume),
                        ("Fondu d'entrée", self.i_fin), ("Fondu de sortie", self.i_fout)):
            r = QHBoxLayout()
            r.addWidget(label(text, "muted"), 1)
            w.setFixedWidth(110)
            r.addWidget(w)
            c.addLayout(r)
        c.addWidget(self.i_boucle)
        c.addWidget(self.i_jusqua)
        rm = button("Retirer ce clip", icon_name="trash", kind="ghost")
        rm.clicked.connect(self.remove_clip)
        c.addWidget(rm)
        c.addSpacing(8)
        c.addWidget(label("PISTE", "section"))
        self.p_volume = _spin(-40, 12, 1, " dB", 0)
        self.p_volume.setAccessibleName("Volume de la piste")
        r = QHBoxLayout()
        r.addWidget(label("Volume de la piste", "muted"), 1)
        self.p_volume.setFixedWidth(110)
        r.addWidget(self.p_volume)
        c.addLayout(r)
        self.p_baisse = QCheckBox("Baisser quand quelqu'un parle")
        self.p_baisse.setAccessibleName("Baisse automatique sous la voix")
        c.addWidget(self.p_baisse)
        self.p_baisse_db = _spin(3, 40, 1, " dB", 0)
        r = QHBoxLayout()
        r.addWidget(label("de", "muted"), 1)
        self.p_baisse_db.setFixedWidth(110)
        r.addWidget(self.p_baisse_db)
        c.addLayout(r)
        c.addStretch()
        self.inspect.addWidget(page)
        col.addWidget(self.inspect)

        for w in (self.i_debut, self.i_volume, self.i_fin, self.i_fout, self.p_volume, self.p_baisse_db):
            w.valueChanged.connect(self._from_inspector)
        for w in (self.i_boucle, self.i_jusqua, self.p_baisse):
            w.toggled.connect(self._from_inspector)
        self._filling = False
        return panel

    def _selection(self):
        cid = self.timeline.sel_clip
        found = self.montage.clip(cid) if cid else None
        return found if found else (None, None)

    def _fill_inspector(self):
        piste, clip = self._selection()
        if clip is None:
            self.inspect.setCurrentIndex(0)
            return
        self._filling = True
        self.inspect.setCurrentIndex(1)
        missing = "" if clip.fichier in self.sons else "\n(fichier introuvable)"
        self.i_name.setText(Path(clip.fichier).name + missing)
        self.i_name.setToolTip(clip.fichier)
        self.i_debut.setValue(clip.debut)
        self.i_volume.setValue(clip.volume_db)
        self.i_fin.setValue(clip.fondu_entree)
        self.i_fout.setValue(clip.fondu_sortie)
        self.i_boucle.setChecked(clip.boucle)
        self.i_jusqua.setChecked(clip.boucle and clip.duree is None)
        self.i_jusqua.setEnabled(clip.boucle)
        self.p_volume.setValue(piste.volume_db)
        self.p_baisse.setChecked(piste.baisse)
        self.p_baisse_db.setValue(piste.baisse_db)
        self.p_baisse_db.setEnabled(piste.baisse)
        self._filling = False

    def _from_inspector(self, *_):
        if self._filling:
            return
        piste, clip = self._selection()
        if clip is None:
            return
        clip.debut = self.i_debut.value()
        clip.volume_db = self.i_volume.value()
        clip.fondu_entree = self.i_fin.value()
        clip.fondu_sortie = self.i_fout.value()
        if self.i_boucle.isChecked() != clip.boucle:
            clip.boucle = self.i_boucle.isChecked()
            if clip.boucle:
                clip.duree = None          # par défaut : la musique tourne jusqu'à la fin
            elif clip.duree is not None:
                clip.duree = min(clip.duree, max(0.2, self.duree_fichier(clip) - clip.entree))
        elif clip.boucle:
            if self.i_jusqua.isChecked():
                clip.duree = None
            elif clip.duree is None:
                clip.duree = self.longueur(clip)
        piste.volume_db = self.p_volume.value()
        piste.baisse = self.p_baisse.isChecked()
        piste.baisse_db = self.p_baisse_db.value()
        self._fill_inspector()
        self.timeline.relayout()
        self.changed()

    # ------------------------------------------------------------ construction
    def rebuild(self):
        while self.headers_col.count():
            item = self.headers_col.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        spacer = QFrame()
        spacer.setFixedHeight(RULER)
        spacer.setStyleSheet(f"background:{theme.BG};")
        self.headers_col.addWidget(spacer)
        self.headers_col.addWidget(PisteHeader(self, None, 0))
        for i, piste in enumerate(self.montage.pistes):
            self.headers_col.addWidget(PisteHeader(self, piste, i + 1))
        self.headers_col.addStretch()
        self.headers.setFixedHeight(RULER + ROW * (1 + len(self.montage.pistes)) + 20)
        self.timeline.relayout()
        self._fill_inspector()
        self._update_time()

    def changed(self):
        """Une modification : on la garde dans la séance et on redessine."""
        self.plan = M.plan(self.project.turns, self.montage, self.duree_source)
        self.project.montage = {} if self.montage.vide() else self.montage.to_dict()
        self.window._mark_dirty()
        self.timeline.relayout()
        self._update_time()
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.stale.setText("Modifié : relance l'écoute pour entendre le changement.")

    def clip_moved(self):
        self._filling = True
        piste, clip = self._selection()
        if clip is not None:
            self.i_debut.setValue(clip.debut)
        self._filling = False

    # ------------------------------------------------------------ actions
    def set_action(self, sid: str, action: str):
        self.montage.actions[sid] = action
        self.changed()

    def _toggle_clean(self, on: bool):
        self.montage.voix_nettoyee = on
        self.changed()

    def _voix_volume(self, v: float):
        self.montage.voix_db = v
        self.changed()

    def _zoom(self, v: int):
        centre = self.timeline.t(self.scroll.horizontalScrollBar().value() + self.scroll.viewport().width() / 2)
        self.timeline.pps = self._pps(v)
        self.timeline.relayout()
        self.scroll.horizontalScrollBar().setValue(int(self.timeline.x(centre) - self.scroll.viewport().width() / 2))

    def _select(self, piste_id: str, clip_id: str):
        self._fill_inspector()

    def rename_piste(self, piste: M.Piste, nom: str):
        if nom.strip() and nom.strip() != piste.nom:
            piste.nom = nom.strip()
            self.changed()

    def mute_piste(self, piste: M.Piste, on: bool):
        piste.muet = on
        self.changed()

    def _choose_file(self) -> str | None:
        start = str(Path(self.project.audio_path).parent) if self.project.audio_path else ""
        path, _ = QFileDialog.getOpenFileName(self, "Choisir une musique ou un son", start, AUDIO_FILTER)
        return path or None

    def add_piste(self, path: str | None = None):
        path = path or self._choose_file()
        if not path:
            return
        piste = M.Piste(nom=Path(path).stem[:40] or "Musique")
        self.montage.pistes.append(piste)
        self._add(piste, path)

    def creer_musique(self):
        from .creation_musique import CreationMusiqueDialog

        dialog = CreationMusiqueDialog(self, 60.0)
        self._creation = dialog
        if dialog.exec() == QDialog.Accepted and dialog.ajoutee:
            self.add_piste(dialog.ajoutee)
        self._creation = None

    def add_clip(self, piste: M.Piste, path: str | None = None):
        path = path or self._choose_file()
        if path:
            self._add(piste, path)

    def _add(self, piste: M.Piste, path: str):
        clip = M.Clip(fichier=os.path.abspath(path), debut=round(self.timeline.playhead, 2))
        if not piste.clips and len(self.montage.pistes) == 1 and self.timeline.playhead < 0.5:
            clip.boucle = True              # première musique : fond sonore sur tout l'entretien
        piste.clips.append(clip)
        self.timeline.sel_piste, self.timeline.sel_clip = piste.id, clip.id
        self._load_sons(then=lambda: (self.rebuild(), self.changed()))

    def remove_clip(self):
        piste, clip = self._selection()
        if clip is None:
            return
        piste.clips.remove(clip)
        self.timeline.sel_clip = ""
        if not piste.clips:
            self.montage.pistes.remove(piste)
        self.rebuild()
        self.changed()

    def remove_piste(self, piste: M.Piste):
        if piste in self.montage.pistes:
            self.montage.pistes.remove(piste)
            if self.timeline.sel_piste == piste.id:
                self.timeline.sel_piste = self.timeline.sel_clip = ""
            self.rebuild()
            self.changed()

    # ------------------------------------------------------------ fichiers de musique
    def _load_sons(self, then=None):
        manquants = sorted({c.fichier for p in self.montage.pistes for c in p.clips
                            if c.fichier not in self.sons and os.path.exists(c.fichier)})
        if not manquants:
            if then:
                then()
            return

        def work(progress, cancel):
            out = {}
            for i, f in enumerate(manquants):
                progress(f"Lecture de {Path(f).name}…", i / len(manquants))
                try:
                    out[f] = M.decode_stereo(f, cancel=cancel)
                except engine.Cancelled:
                    raise
                except Exception as exc:
                    engine.log(f"Montage : lecture impossible de {f} : {exc!r}")
            return out

        def done(out):
            for f, son in out.items():
                self.sons[f] = son
                self.peaks[f] = M.apercu(son)
            bad = [f for f in manquants if f not in out]
            if bad:
                QMessageBox.warning(self, "Montage audio", "Ce fichier n'a pas pu être lu :\n" + "\n".join(bad))
            if then:
                then()
            else:
                self.rebuild()

        self._run(work, done)

    # ------------------------------------------------------------ tâches de fond
    def _run(self, fn, done):
        if self.task and self.task.isRunning():
            return
        self.task = Tache(fn, self)
        self.progress.demarrer("Préparation…")
        self.progress.show()
        self.task.progress.connect(self.progress.maj)
        self.task.done.connect(lambda r: (self.progress.hide(), done(r)))
        self.task.failed.connect(lambda msg: (self.progress.hide(), QMessageBox.warning(self, "Montage audio", msg)))
        self.task.cancelled.connect(self.progress.hide)
        self.task.start()

    def render(self, then):
        """Rend le montage (ou réutilise le dernier rendu s'il est identique), puis `then(fichier)`."""
        src = self.source()
        if not (src and os.path.exists(src)):
            QMessageBox.warning(self, "Montage audio", "L'enregistrement original est introuvable.")
            return
        sig = M.signature(self.project, self.montage, src)
        if self.rendu and self.rendu[0] == sig and os.path.exists(self.rendu[1]):
            then(self.rendu[1])
            return
        out = _montages_dir() / f"apercu-{sig}.wav"
        project, montage, sons = self.project, M.Montage.from_dict(self.montage.to_dict()), dict(self.sons)
        attenuations = project.attenuations if src == project.audio_path else None

        def work(progress, cancel):
            return str(M.rendre(project, montage, src, out, progress, cancel, sons=sons, attenuations=attenuations))

        def done(path):
            old = self.rendu[1] if self.rendu else None
            self.rendu = (sig, path)
            if old and old != path:
                QTimer.singleShot(1500, lambda: _effacer(old))
            then(path)

        self._run(work, done)

    # ------------------------------------------------------------ écoute
    def toggle_play(self):
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
            return
        start = self.timeline.playhead

        def play(path):
            self.stale.setText("")
            if self.player.source() != QUrl.fromLocalFile(path):
                self.player.setSource(QUrl.fromLocalFile(path))
            self.player.setPosition(int(start * 1000))
            self.player.play()

        self.render(play)

    def _seek(self, t: float):
        if self.player.playbackState() != QMediaPlayer.StoppedState and not self.player.source().isEmpty():
            self.player.setPosition(int(t * 1000))
        self._update_time()

    def _position(self, ms: int):
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.timeline.playhead = ms / 1000
            self.timeline.update()
            x = self.timeline.x(self.timeline.playhead)
            bar = self.scroll.horizontalScrollBar()
            if not (bar.value() <= x <= bar.value() + self.scroll.viewport().width() - 40):
                bar.setValue(int(x - 80))
            self._update_time()

    def _play_state(self, state):
        playing = state == QMediaPlayer.PlayingState
        self.play_btn.setText("Pause" if playing else "Écouter")
        self.play_btn.setIcon(icon("pause" if playing else "play", theme.BG, 18))

    def _update_time(self):
        self.time_lbl.setText(f"{format_time(self.timeline.playhead)} / {format_time(self.timeline.duree_totale())}")

    # ------------------------------------------------------------ export
    def export(self):
        base = Path(self.window.project_path or self.project.audio_path or "montage").with_suffix("")
        path, filt = QFileDialog.getSaveFileName(self, "Exporter le montage", f"{base} (montage).mp3",
                                                 "MP3 (*.mp3);;WAV (*.wav)")
        if not path:
            return
        if not Path(path).suffix:
            path += ".wav" if "WAV" in filt else ".mp3"
        protected = [self.project.audio_path, self.window.cleaned_path()] + [c.fichier for p in self.montage.pistes
                                                                          for c in p.clips]
        if any(f and os.path.normcase(os.path.abspath(f)) == os.path.normcase(os.path.abspath(path)) for f in protected):
            QMessageBox.warning(self, "Montage audio", "Choisis un autre nom : un fichier d'origine ne doit pas être écrasé.")
            return
        self.export_to(path)

    def export_to(self, path: str, quiet: bool = False):
        def write(wav):
            try:
                if path.lower().endswith(".mp3"):
                    M.en_mp3(wav, path)
                else:
                    shutil.copyfile(wav, path)
            except PermissionError:
                QMessageBox.warning(self, "Export impossible", "Le fichier est peut-être ouvert dans un autre logiciel. "
                                    "Ferme-le puis réessaie.")
                return
            except Exception as exc:
                engine.log(f"Montage : export {path} : {exc!r}")
                QMessageBox.warning(self, "Export impossible", f"{exc}\n\nEssaie l'export en WAV.")
                return
            self.exported = path
            if not quiet:
                QMessageBox.information(self, "Export terminé", f"{Path(path).name} est prêt.")

        self.render(write)

    def done(self, result):
        self.player.stop()
        self.player.setSource(QUrl())
        if self.task and self.task.isRunning():
            self.task.stop.set()
            self.task.wait(3000)
        super().done(result)


def _effacer(path: str) -> None:
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass
