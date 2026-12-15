"""Fenêtres du nettoyage audio et des modules d'IA. Tous les calculs tournent dans un fil
séparé (l'interface reste fluide), avec progression réelle, temps restant et annulation."""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from PySide6.QtCore import QThread, QTimer, QUrl, Qt, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QProgressBar,
    QScrollArea, QSlider, QVBoxLayout, QWidget,
)

from .. import engine
from ..nettoyage import modeles
from ..nettoyage.analyse import FOND, PONCTUELS
from ..nettoyage.moteurs import NOMS
from ..nettoyage.pipeline import AVERTISSEMENT_INTENSIF, PRESETS, Reglages
from . import theme
from .dialogs import _dialog_frame, _field, _notice
from .widgets import Segmented, button, icon, label

APERCU_SECONDES = 20.0


def _supprimer(path: str) -> None:
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:  # encore ouvert quelque part : il sera remplacé au prochain nettoyage
        engine.log(f"Nettoyage : {path} encore utilisé, non supprimé")


class Tache(QThread):
    """Exécute `fn(progress, cancel)` en arrière-plan."""

    progress = Signal(str, float)
    done = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn
        self.stop = threading.Event()

    def run(self):
        try:
            result = self.fn(lambda t, v: self.progress.emit(t, v), self.stop.is_set)
        except engine.Cancelled:
            self.cancelled.emit()
        except Exception as exc:
            engine.log(f"Tâche de nettoyage : {exc!r}")
            self.failed.emit(str(exc) or exc.__class__.__name__)
        else:
            self.done.emit(result)


class Progression(QFrame):
    """Barre de progression + étape + temps restant + bouton Annuler (intégrée aux fenêtres)."""

    annuler = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("card")
        col = QVBoxLayout(self)
        col.setContentsMargins(14, 12, 14, 12)
        col.setSpacing(8)
        row = QHBoxLayout()
        self.texte = label("", None, True)
        row.addWidget(self.texte, 1)
        self.pct = label("", "mono")
        row.addWidget(self.pct)
        self.btn = button("Annuler")
        self.btn.clicked.connect(self._annuler)
        row.addWidget(self.btn)
        col.addLayout(row)
        self.bar = QProgressBar()
        self.bar.setFixedHeight(8)
        col.addWidget(self.bar)
        self.hide()

    def demarrer(self, texte: str):
        self.texte.setText(texte)
        self.pct.setText("")
        self.bar.setRange(0, 0)
        self.btn.setEnabled(True)
        self.show()

    def maj(self, texte: str, v: float):
        self.texte.setText(texte)
        if v < 0:
            self.bar.setRange(0, 0)
            self.pct.setText("")
        else:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(v * 1000))
            self.pct.setText(f"{int(v * 100)} %")

    def _annuler(self):
        self.btn.setEnabled(False)
        self.texte.setText("Arrêt en cours…")
        self.annuler.emit()


# ---------------------------------------------------------------- modules d'IA

class ModulesDialog(QDialog):
    """Installer, vérifier, activer / désactiver ou supprimer chaque module d'IA."""

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumWidth(760)
        layout = _dialog_frame(self, "Modules d'IA", "Tout fonctionne sur cet ordinateur, hors ligne une fois installé. "
                                                     "Chaque module est facultatif et indépendant.", "chip")
        self.rows = QVBoxLayout()
        self.rows.setSpacing(8)
        layout.addLayout(self.rows)
        self.progress = Progression()
        layout.addWidget(self.progress)
        cpu = os.cpu_count() or 1
        gpu = "carte graphique NVIDIA utilisée pour la transcription" if engine._cuda_available() else \
            "pas de carte graphique compatible : tout tourne sur le processeur"
        layout.addWidget(label(f"Calcul : processeur ({cpu} cœurs) — {gpu}. Le nettoyage tourne sur le processeur.", "muted", True))
        bottom = QHBoxLayout()
        bottom.addStretch()
        close = button("Fermer", kind="primary")
        close.clicked.connect(self.accept)
        bottom.addWidget(close)
        layout.addLayout(bottom)
        self.task: Tache | None = None
        self.refresh()

    def refresh(self):
        from .pages import clear

        clear(self.rows)
        for m in modeles.MODULES.values():
            card = QFrame()
            card.setObjectName("card")
            row = QHBoxLayout(card)
            row.setContentsMargins(16, 12, 16, 12)
            row.setSpacing(14)
            texts = QVBoxLayout()
            texts.setSpacing(2)
            texts.addWidget(label(m.nom, "h3"))
            texts.addWidget(label(m.role, "muted", True))
            texts.addWidget(label(f"Licence : {m.licence} · {m.taille_mo:.0f} Mo · {m.source}", "muted", True))
            row.addLayout(texts, 1)
            if not modeles.disponible_ici(m.id):
                row.addWidget(label("Windows uniquement", "muted"))
            elif modeles.installe(m.id):
                on = QCheckBox("Activé")
                on.setChecked(modeles.active(m.id))
                on.toggled.connect(lambda v, mid=m.id: (modeles.set_active(mid, v), self.changed.emit()))
                row.addWidget(on)
                ok = QLabel("Installé ✓")
                ok.setStyleSheet("color:#95B3A6; font-weight:600;")
                row.addWidget(ok)
                rm = button("Supprimer", kind="ghost")
                rm.clicked.connect(lambda _=False, mid=m.id: self._supprimer(mid))
                row.addWidget(rm)
            else:
                inst = button("Installer", icon_name="download", kind="primary")
                inst.clicked.connect(lambda _=False, mid=m.id: self.installer([mid]))
                inst.setEnabled(self.task is None)
                row.addWidget(inst)
            self.rows.addWidget(card)
        manquants = [m.id for m in modeles.MODULES.values() if modeles.disponible_ici(m.id) and not modeles.installe(m.id)]
        if manquants and self.task is None:
            total = sum(modeles.MODULES[i].taille for i in manquants) / 1e6
            all_btn = button(f"Tout installer ({total:.0f} Mo)", icon_name="download")
            all_btn.clicked.connect(lambda: self.installer(manquants))
            self.rows.addWidget(all_btn, 0, Qt.AlignRight)

    def installer(self, ids: list[str]):
        def work(progress, cancel):
            for mid in ids:
                modeles.installer(mid, progress, cancel)
            return ids

        self.task = Tache(work, self)
        self.task.progress.connect(self.progress.maj)
        self.task.done.connect(lambda _: self._fin("Modules installés et vérifiés."))
        self.task.failed.connect(lambda msg: self._fin(msg, erreur=True))
        self.task.cancelled.connect(lambda: self._fin("Téléchargement annulé (il reprendra où il s'est arrêté)."))
        self.progress.annuler.connect(self.task.stop.set)
        self.progress.demarrer("Préparation du téléchargement…")
        self.task.start()
        self.refresh()

    def _fin(self, message: str, erreur: bool = False):
        if self.task:
            self.task.wait()
        self.task = None
        self.progress.hide()
        self.refresh()
        self.changed.emit()
        if erreur:
            QMessageBox.warning(self, "Modules d'IA", message)

    def _supprimer(self, mid: str):
        if QMessageBox.question(self, "Modules d'IA", f"Supprimer {modeles.MODULES[mid].nom} de cet ordinateur ?\n"
                                "Tu pourras le réinstaller plus tard.") == QMessageBox.Yes:
            modeles.supprimer(mid)
            self.refresh()
            self.changed.emit()

    def reject(self):
        if self.task:
            self.task.stop.set()
            self.task.wait(5000)
        super().reject()

    def accept(self):
        if self.task:
            self.task.stop.set()
            self.task.wait(5000)
        super().accept()


# ---------------------------------------------------------------- nettoyage

class NettoyageDialog(QDialog):
    """Réglages, analyse, préécoute avant / après, application et retour à l'original."""

    applied = Signal(dict)
    reverted = Signal()
    zones_changed = Signal(list)

    def __init__(self, project, position: float = 0.0, parent=None):
        super().__init__(parent)
        self.project = project
        self.position = position
        self.audio = project.audio_path
        self.analyse = None
        self.task: Tache | None = None
        self.apercu: dict[str, str] = {}
        self.setMinimumSize(900, 760)
        saved = project.cleaning.get("reglages") if project.cleaning else None
        self.reglages = Reglages.from_dict(saved)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("page")
        scroll.setWidget(body)
        outer.addWidget(scroll)
        self.setWindowTitle("Nettoyage audio")
        self._build(body)

    # ----- construction -----
    def _build(self, body: QWidget):
        col = QVBoxLayout(body)
        col.setContentsMargins(28, 24, 28, 22)
        col.setSpacing(14)
        head = QHBoxLayout()
        head.setSpacing(14)
        ico = QLabel()
        ico.setPixmap(icon("sparkle", theme.VIOLET_SOFT, 22).pixmap(22, 22))
        ico.setFixedSize(48, 48)
        ico.setAlignment(Qt.AlignCenter)
        ico.setStyleSheet("background:#131C19; border:1px solid #2F4540; border-radius:2px;")
        head.addWidget(ico)
        head.addWidget(label("Nettoyage audio", "h2"), 1)
        col.addLayout(head)
        col.addWidget(label("L'enregistrement original n'est jamais modifié : le résultat est une copie, "
                            "que tu peux comparer, garder ou abandonner.", "muted", True))

        self.mode = Segmented([("Automatique", "auto"), ("Personnalisé", "perso")], self.reglages.mode)
        self.mode.changed.connect(self._mode_change)
        col.addLayout(_field("Mode", self.mode))

        self.auto_box = QFrame()
        self.auto_box.setObjectName("card")
        ab = QVBoxLayout(self.auto_box)
        ab.setContentsMargins(16, 12, 16, 12)
        self.auto_text = label("Analyse de l'enregistrement en cours…", None, True)
        ab.addWidget(self.auto_text)
        col.addWidget(self.auto_box)

        self.perso_box = QWidget()
        pb = QVBoxLayout(self.perso_box)
        pb.setContentsMargins(0, 0, 0, 0)
        pb.setSpacing(12)
        courts = {"leger": "Voix les plus naturelles", "equilibre": "Recommandé", "intensif": "Nettoyage poussé"}
        self.preset = Segmented([(f"{v[0]}\n{courts[k]}", k) for k, v in PRESETS.items()], self.reglages.preset, card=True)
        for b, (k, v) in zip(self.preset.group.buttons(), PRESETS.items()):
            b.setToolTip(v[2])
        for b in self.preset.group.buttons():
            b.setMinimumHeight(72)
            b.setStyleSheet("text-align:left;")
        self.preset.changed.connect(self._preset_change)
        pb.addLayout(_field("Préréglage", self.preset))
        srow = QHBoxLayout()
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setValue(self.reglages.intensite)
        self.slider_val = label("", "mono")
        self.slider_val.setFixedWidth(48)
        self.slider.valueChanged.connect(self._intensite_change)
        srow.addWidget(self.slider, 1)
        srow.addWidget(self.slider_val)
        pb.addLayout(_field("Intensité de la réduction du bruit", srow))
        self.warning = _notice(AVERTISSEMENT_INTENSIF)
        pb.addWidget(self.warning)

        self.fond = QCheckBox("Bruits de fond continus (souffle, ventilation, circulation, ambiance)")
        self.fond.setToolTip("Réduits par le moteur choisi : " + ", ".join(v[0].lower() for v in FOND.values()))
        self.fond.setChecked(self.reglages.fond)
        pb.addWidget(self.fond)
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)
        self.cats: dict[str, QCheckBox] = {}
        for i, (key, (name, _)) in enumerate(PONCTUELS.items()):
            cb = QCheckBox(name)
            cb.setChecked(key in self.reglages.ponctuels)
            self.cats[key] = cb
            grid.addWidget(cb, i // 2, i % 2)
        pb.addLayout(_field("Bruits ponctuels à atténuer", grid))
        self.cats_hint = label("", "muted", True)
        pb.addWidget(self.cats_hint)
        self.voix = QCheckBox("Préserver les voix (quand un bruit couvre la parole, la voix passe avant)")
        self.voix.setChecked(self.reglages.preserver_voix)
        pb.addWidget(self.voix)
        self.norm = QCheckBox("Normaliser le volume (rapproche les voix faibles et fortes)")
        self.norm.setChecked(self.reglages.normaliser)
        pb.addWidget(self.norm)
        col.addWidget(self.perso_box)

        self.moteur = QComboBox()
        self._fill_moteurs()
        mrow = QHBoxLayout()
        mrow.addWidget(self.moteur, 1)
        mods = button("Modules d'IA…", icon_name="chip")
        mods.clicked.connect(self._modules)
        mrow.addWidget(mods)
        col.addLayout(_field("Moteur de réduction du bruit", mrow))
        self.modules_text = label("", "muted", True)
        col.addWidget(self.modules_text)

        self.zones_box = QVBoxLayout()
        self.zones_box.setSpacing(4)
        col.addLayout(self.zones_box)
        self._zones_refresh()

        self.progress = Progression()
        self.progress.annuler.connect(lambda: self.task and self.task.stop.set())
        col.addWidget(self.progress)

        # préécoute avant / après
        pv = QFrame()
        pv.setObjectName("card")
        pr = QHBoxLayout(pv)
        pr.setContentsMargins(16, 12, 16, 12)
        pr.setSpacing(12)
        self.preview_btn = button(f"Préécouter {int(APERCU_SECONDES)} s", icon_name="ear")
        self.preview_btn.setToolTip("Nettoie un extrait à partir de la position de lecture actuelle")
        self.preview_btn.clicked.connect(self.preecouter)
        pr.addWidget(self.preview_btn)
        self.ab = Segmented([("Avant", "avant"), ("Après", "apres")], "apres")
        self.ab.changed.connect(self._ab_change)
        self.ab.setEnabled(False)
        pr.addWidget(self.ab, 1)
        self.play = button("Écouter", icon_name="play")
        self.play.setEnabled(False)
        self.play.clicked.connect(self._play_toggle)
        pr.addWidget(self.play)
        col.addWidget(pv)
        self.preview_info = label("", "muted", True)
        col.addWidget(self.preview_info)
        col.addStretch()

        bottom = QHBoxLayout()
        self.reset_btn = button("Réinitialiser les réglages", kind="flat")
        self.reset_btn.clicked.connect(self.reinitialiser)
        bottom.addWidget(self.reset_btn)
        self.revert_btn = button("Revenir à l'original", icon_name="refresh", kind="ghost")
        self.revert_btn.setToolTip("Abandonne la version nettoyée (l'original n'a jamais été modifié)")
        self.revert_btn.clicked.connect(self.revenir)
        self.revert_btn.setVisible(bool(self.project.cleaning))
        bottom.addWidget(self.revert_btn)
        bottom.addStretch()
        close = button("Fermer")
        close.clicked.connect(self.reject)
        bottom.addWidget(close)
        self.apply_btn = button("Appliquer à tout l'enregistrement", icon_name="sparkle", kind="primary")
        self.apply_btn.clicked.connect(self.appliquer)
        bottom.addWidget(self.apply_btn)
        col.addLayout(bottom)

        self.player = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.player.setAudioOutput(self.output)
        self.player.playbackStateChanged.connect(self._play_state)

        self._mode_change(self.mode.value())
        self._intensite_change(self.slider.value())
        self._modules_state()
        QTimer.singleShot(50, self.analyser)

    def _zones_refresh(self):
        from ..nettoyage.manuel import texte_temps
        from .pages import clear

        clear(self.zones_box)
        zones = self.project.attenuations
        if not zones:
            self.zones_box.addWidget(label("Une toux précise à retirer ? Glisse sur la forme d'onde, ou menu Lecture → "
                                           "« Atténuer un passage » (Ctrl+K).", "muted", True))
            return
        self.zones_box.addWidget(label("Passages baissés à la main (gardés quand tu relances le nettoyage) :", "section"))
        for a, b in zones:
            r = QHBoxLayout()
            r.addWidget(label(f"{texte_temps(a)}  →  {texte_temps(b)}", "mono"), 1)
            rest = button("Rétablir", kind="flat")
            rest.clicked.connect(lambda _=False, z=(a, b): self._retablir(z))
            r.addWidget(rest)
            self.zones_box.addLayout(r)

    def _retablir(self, z):
        zones = [list(x) for x in self.project.attenuations if tuple(x) != tuple(z)]
        self.zones_changed.emit(zones)
        QTimer.singleShot(0, self._zones_refresh)

    def _fill_moteurs(self):
        current = self.moteur.currentData() if self.moteur.count() else self.reglages.moteur
        self.moteur.blockSignals(True)
        self.moteur.clear()
        for key in ("auto", "deepfilternet3", "dpdfnet", "classique"):
            text = NOMS[key]
            if key in modeles.MODULES:
                if not modeles.disponible_ici(key):
                    continue
                if not modeles.utilisable(key):
                    text += " — non installé" if not modeles.installe(key) else " — désactivé"
            self.moteur.addItem(text, key)
        self.moteur.setCurrentIndex(max(0, self.moteur.findData(current)))
        self.moteur.blockSignals(False)

    def _modules_state(self):
        from ..nettoyage import moteurs

        best = moteurs.candidats("auto")[0]
        missing = [modeles.MODULES[m].nom for m in modeles.MODULES if modeles.disponible_ici(m) and not modeles.utilisable(m)]
        text = f"Moteur utilisé en automatique : {NOMS[best]}."
        if missing:
            text += " Modules non installés ou désactivés : " + ", ".join(missing) + \
                    ". Sans eux, le nettoyage fonctionne quand même (filtre classique, sans détection des toux ni repérage fin de la parole)."
        self.modules_text.setText(text)
        ced = modeles.utilisable("ced")
        for cb in self.cats.values():
            cb.setEnabled(ced)
        self.cats_hint.setText("" if ced else "La détection des bruits ponctuels demande le module CED (Modules d'IA…).")
        self.cats_hint.setVisible(not ced)

    # ----- réglages -----
    def lire_reglages(self) -> Reglages:
        r = Reglages(
            mode=self.mode.value(), preset=self.preset.value(), intensite=self.slider.value(), fond=self.fond.isChecked(),
            ponctuels=[k for k, cb in self.cats.items() if cb.isChecked()], preserver_voix=self.voix.isChecked(),
            normaliser=self.norm.isChecked(), moteur=self.moteur.currentData() or "auto",
        )
        if r.mode == "auto" and self.analyse is not None:
            from ..nettoyage.pipeline import choix_automatique

            auto, _ = choix_automatique(self.analyse, r)
            auto.moteur = r.moteur
            return auto
        return r

    def _mode_change(self, mode):
        self.auto_box.setVisible(mode == "auto")
        self.perso_box.setVisible(mode == "perso")

    def _preset_change(self, key):
        self.slider.setValue(PRESETS[key][1])

    def _intensite_change(self, v: int):
        self.slider_val.setText(f"{v} %")
        self.warning.setVisible(v >= 75)

    def reinitialiser(self):
        r = Reglages()
        self.mode.set_value(r.mode)
        self.preset.set_value(r.preset)
        self.slider.setValue(r.intensite)
        self.fond.setChecked(r.fond)
        for k, cb in self.cats.items():
            cb.setChecked(k in r.ponctuels)
        self.voix.setChecked(r.preserver_voix)
        self.norm.setChecked(r.normaliser)
        self.moteur.setCurrentIndex(max(0, self.moteur.findData("auto")))
        self._mode_change(r.mode)

    def _modules(self):
        d = ModulesDialog(self)
        d.changed.connect(self._fill_moteurs)
        d.changed.connect(self._modules_state)
        d.exec()
        self._fill_moteurs()
        self._modules_state()
        self.analyse = None
        self.analyser()

    # ----- tâches -----
    def _busy(self, on: bool):
        for w in (self.apply_btn, self.preview_btn, self.reset_btn, self.revert_btn):
            w.setEnabled(not on)

    def _lancer(self, fn, texte, done):
        if self.task is not None:
            return
        self.task = Tache(fn, self)
        self.task.progress.connect(self.progress.maj)
        self.task.done.connect(lambda res: self._fini(done, res))
        self.task.failed.connect(lambda msg: self._fini(None, None, msg))
        self.task.cancelled.connect(lambda: self._fini(None, None, ""))
        self.progress.demarrer(texte)
        self._busy(True)
        self.task.start()

    def _fini(self, done, result, error: str | None = None):
        if self.task:
            self.task.wait()
        self.task = None
        self.progress.hide()
        self._busy(False)
        if error:
            QMessageBox.warning(self, "Nettoyage audio", error)
        elif done is not None:
            done(result)

    def analyser(self):
        if not (self.audio and os.path.exists(self.audio)):
            self.auto_text.setText("Enregistrement introuvable.")
            self._busy(True)
            return
        from ..nettoyage.analyse import analyser

        audio = self.audio
        self._lancer(lambda p, c: analyser(audio, p, c), "Analyse de l'enregistrement…", self._analyse_ok)

    def _analyse_ok(self, a):
        from ..nettoyage.pipeline import choix_automatique

        self.analyse = a
        _, texte = choix_automatique(a, self.lire_reglages())
        self.auto_text.setText(texte)

    def preecouter(self):
        from ..nettoyage.analyse import analyser, dossier_cache
        from ..nettoyage.flux import WavWriter, iter_audio
        from ..nettoyage.moteurs import SR
        from ..nettoyage.pipeline import rendre

        self.player.stop()
        self.player.setSource(QUrl())
        r = self.lire_reglages()
        full = self.analyse
        debut = max(0.0, min(self.position, (full.duree if full else self.project.duration) - APERCU_SECONDES))
        audio = self.audio

        def work(progress, cancel):
            a, origine = (full, 0.0) if full is not None else (analyser(audio, progress, cancel, debut, APERCU_SECONDES), debut)
            avant = dossier_cache() / "apercu-avant.wav"
            w = WavWriter(avant, SR)
            for block in iter_audio(audio, SR, debut, APERCU_SECONDES):
                w.write(block)
            w.close()
            started = time.monotonic()
            rendu = rendre(audio, r, a, dossier_cache() / "apercu-apres.wav", debut, APERCU_SECONDES, progress, cancel, origine)
            return {"avant": str(avant), "apres": rendu.chemin, "moteur": rendu.moteur, "note": rendu.note,
                    "temps": time.monotonic() - started, "debut": debut}

        self._lancer(work, "Préparation de l'extrait…", self._apercu_ok)

    def _apercu_ok(self, res):
        from ..engine import _clock

        self.apercu = res
        self.ab.setEnabled(True)
        self.play.setEnabled(True)
        self.ab.set_value("apres")
        info = (f"Extrait de {_clock(res['debut'])} à {_clock(res['debut'] + APERCU_SECONDES)} — moteur "
                f"{NOMS[res['moteur']]}, calculé en {res['temps']:.1f} s. Bascule Avant / Après pendant l'écoute.")
        if res.get("note"):
            info += " " + res["note"]
        self.preview_info.setText(info)
        from PySide6.QtMultimedia import QMediaDevices

        self._charger("apres", 0, bool(QMediaDevices.audioOutputs()))  # lecture auto s'il y a une sortie son

    def _charger(self, which: str, position_ms: int, play: bool):
        self.player.setSource(QUrl.fromLocalFile(self.apercu[which]))
        if position_ms:
            self.player.setPosition(position_ms)
        if play:
            self.player.play()

    def _ab_change(self, which):
        if not self.apercu:
            return
        pos = self.player.position()
        playing = self.player.playbackState() == QMediaPlayer.PlayingState
        self._charger(which, pos, playing)

    def _play_toggle(self):
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            if self.player.source().isEmpty() and self.apercu:
                self._charger(self.ab.value(), 0, False)
            self.player.play()

    def _play_state(self, state):
        playing = state == QMediaPlayer.PlayingState
        self.play.setText("Pause" if playing else "Écouter")

    def appliquer(self):
        from ..nettoyage.analyse import analyser
        from ..nettoyage.pipeline import rendre

        self.player.stop()
        self.player.setSource(QUrl())
        r = self.lire_reglages()
        audio = self.audio
        full = self.analyse

        zones = [tuple(z) for z in self.project.attenuations]

        def work(progress, cancel):
            from ..nettoyage.analyse import cle, dossier_cache
            from ..nettoyage.manuel import appliquer_zones

            a = full if full is not None else analyser(audio, progress, cancel)
            rendu = rendre(audio, r, a, progress=progress, cancel=cancel)
            final = rendu.chemin
            if zones:  # les passages baissés à la main restent baissés
                target = dossier_cache() / f"attenue-{cle(audio, str(zones))}-{int(time.time() * 1000) % 10**10}.wav"
                final = str(appliquer_zones(rendu.chemin, target, zones, cancel=cancel))
            return r, rendu, final

        self._lancer(work, "Nettoyage de l'enregistrement…", self._applique)

    def _applique(self, res):
        r, rendu, final = res
        olds = {self.project.cleaning.get(k) for k in ("fichier", "base")} if self.project.cleaning else set()
        cleaning = {
            "version": 1, "reglages": r.to_dict(), "base": rendu.chemin, "fichier": final, "moteur": rendu.moteur,
            "date": time.strftime("%Y-%m-%d %H:%M"), "secondes": round(rendu.secondes, 1),
        }
        self.applied.emit(cleaning)  # le lecteur passe d'abord sur la nouvelle version…
        keep = {os.path.normcase(rendu.chemin), os.path.normcase(final)}
        for old in olds:
            if old and os.path.normcase(old) not in keep:
                QTimer.singleShot(1500, lambda o=old: _supprimer(o))  # …puis l'ancienne est supprimée
        msg = f"Nettoyage terminé avec {NOMS[rendu.moteur]} en {rendu.secondes:.0f} s."
        if rendu.note:
            msg += "\n" + rendu.note
        msg += "\n\nCoche « Audio nettoyé » sous la transcription pour comparer avec l'original."
        QMessageBox.information(self, "Nettoyage audio", msg)
        self.revert_btn.setVisible(True)

    def revenir(self):
        if QMessageBox.question(self, "Nettoyage audio", "Abandonner la version nettoyée (et les passages baissés à la "
                                "main) et revenir à l'original ?\n(L'original n'a jamais été modifié.)") != QMessageBox.Yes:
            return
        olds = {self.project.cleaning.get(k) for k in ("fichier", "base")} if self.project.cleaning else set()
        self.reverted.emit()  # le lecteur revient à l'original et libère les fichiers
        for old in olds:
            if old:
                QTimer.singleShot(1500, lambda o=old: _supprimer(o))
        QTimer.singleShot(0, self._zones_refresh)
        self.revert_btn.setVisible(False)

    def reject(self):
        if self.task is not None:
            self.task.stop.set()
            self.task.wait(10000)
        self.player.stop()
        super().reject()


# ---------------------------------------------------------------- passages atténués à la main

class AttenuationDialog(QDialog):
    """« Il y a une toux vers 9:35 » : le logiciel repère le bruit dans le passage indiqué et
    ne baisse que lui (les mots autour restent intacts). On peut aussi baisser tout le passage."""

    def __init__(self, project, debut: float, fin: float, player=None, parent=None):
        super().__init__(parent)
        from ..nettoyage.manuel import texte_temps

        self.project = project
        self.player = player
        self.zones: list[tuple[float, float]] = []
        self.found: list[tuple[QCheckBox, tuple[float, float]]] = []
        self.task: Tache | None = None
        self.setMinimumSize(680, 340)
        layout = _dialog_frame(self, "Atténuer un passage", "Indique à peu près où se trouve la toux ou le bruit : "
                               "le logiciel le repère et ne baisse que lui, les mots autour restent intacts. "
                               "L'original n'est jamais modifié.", "sparkle")
        from PySide6.QtWidgets import QLineEdit

        row = QHBoxLayout()
        self.debut = QLineEdit(texte_temps(debut))
        self.fin = QLineEdit(texte_temps(fin))
        for w in (self.debut, self.fin):
            w.setFixedWidth(110)
            w.setToolTip("Minutes:secondes, par exemple 9:34,5")
        row.addLayout(_field("De", self.debut))
        row.addLayout(_field("À", self.fin))
        listen = button("Écouter ce passage", icon_name="ear")
        listen.clicked.connect(lambda: self._ecouter(*self._bornes()))
        search = button("Repérer le bruit", icon_name="search")
        search.clicked.connect(self.reperer)
        col = QVBoxLayout()
        col.addStretch()
        r2 = QHBoxLayout()
        r2.addWidget(listen)
        r2.addWidget(search)
        col.addLayout(r2)
        row.addLayout(col)
        row.addStretch()
        layout.addLayout(row)

        self.box = QFrame()
        self.box.setObjectName("card")
        self.rows = QVBoxLayout(self.box)
        self.rows.setContentsMargins(16, 12, 16, 12)
        self.rows.setSpacing(8)
        self.info = label("Recherche du bruit dans ce passage…", None, True)
        self.rows.addWidget(self.info)
        layout.addWidget(self.box)

        bottom = QHBoxLayout()
        bottom.addStretch()
        close = button("Annuler")
        close.clicked.connect(self.reject)
        bottom.addWidget(close)
        self.all_btn = button("Baisser tout le passage", kind="ghost")
        self.all_btn.setToolTip("Baisse tout, y compris les mots éventuels de ce passage")
        self.all_btn.clicked.connect(self._tout)
        bottom.addWidget(self.all_btn)
        self.ok_btn = button("Baisser les bruits repérés", icon_name="check", kind="primary")
        self.ok_btn.setEnabled(False)
        self.ok_btn.clicked.connect(self._reperes)
        bottom.addWidget(self.ok_btn)
        layout.addLayout(bottom)
        QTimer.singleShot(50, self.reperer)

    def _bornes(self) -> tuple[float, float]:
        from ..nettoyage.manuel import lire_temps

        try:
            a, b = lire_temps(self.debut.text()), lire_temps(self.fin.text())
        except ValueError:
            QMessageBox.warning(self, "Atténuer un passage", "Écris les moments sous la forme 9:34,5.")
            raise
        a, b = min(a, b), max(a, b)
        dur = self.project.duration or b
        return max(0.0, a), min(dur, b)

    def _ecouter(self, a: float, b: float):
        if self.player is None:
            return
        self.player.play_from(max(0.0, a))
        QTimer.singleShot(int(max(0.5, b - a) * 1000 / max(0.25, self.player.speed.currentData() or 1.0)) + 150,
                          self.player.pause)

    def reperer(self):
        from ..nettoyage.manuel import reperer_bruits, texte_temps
        from .pages import clear

        try:
            a, b = self._bornes()
        except ValueError:
            return
        if self.task is not None:
            return
        clear(self.rows)
        self.found = []
        self.info = label("Recherche du bruit dans ce passage…", None, True)
        self.rows.addWidget(self.info)
        self.ok_btn.setEnabled(False)
        audio = self.project.audio_path

        def done(zones):
            self.task = None
            clear(self.rows)
            if not zones:
                self.rows.addWidget(label("Aucun bruit net repéré dans ce passage (seulement de la parole, ou un bruit "
                                          "faible). Élargis le passage ou baisse-le en entier.", None, True))
                return
            self.rows.addWidget(label("Bruits repérés (écoute-les avant de valider) :", "section"))
            for z in zones:
                r = QHBoxLayout()
                cb = QCheckBox(f"{texte_temps(z[0])}  →  {texte_temps(z[1])}   ({(z[1] - z[0]):.1f} s)".replace(".", ","))
                cb.setChecked(True)
                cb.toggled.connect(lambda _=False: self.ok_btn.setEnabled(any(c.isChecked() for c, _ in self.found)))
                r.addWidget(cb, 1)
                ecoute = button("Écouter", icon_name="play", kind="flat")
                ecoute.clicked.connect(lambda _=False, z=z: self._ecouter(z[0] - 1.0, z[1] + 1.0))
                r.addWidget(ecoute)
                self.rows.addLayout(r)
                self.found.append((cb, z))
            self.ok_btn.setEnabled(True)

        def failed(msg):
            self.task = None
            clear(self.rows)
            self.rows.addWidget(label(f"Repérage impossible : {msg}", None, True))

        self.task = Tache(lambda p, c: reperer_bruits(audio, a, b), self)
        self.task.done.connect(done)
        self.task.failed.connect(failed)
        self.task.start()

    def _tout(self):
        try:
            self.zones = [self._bornes()]
        except ValueError:
            return
        self.accept()

    def _reperes(self):
        self.zones = [z for cb, z in self.found if cb.isChecked()]
        if self.zones:
            self.accept()

    def done(self, r):
        if self.task is not None:
            self.task.wait(10000)
        super().done(r)
