"""Fenêtre « Créer une musique » : l'IA Stable Audio 3 compose une musique instrumentale sur cet
ordinateur (carte graphique NVIDIA conseillée), à partir d'un style et d'une courte description."""
from __future__ import annotations

import re
import time
from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDoubleSpinBox, QFrame, QHBoxLayout, QLineEdit, QMessageBox, QStackedWidget,
    QVBoxLayout, QWidget,
)

from .. import engine
from .. import musique_ia as MI
from .dialogs import _dialog_frame, _field
from .nettoyage import Progression, Tache
from .widgets import button, icon, label


def dossier_musiques() -> Path:
    d = engine.data_dir() / "musiques-creees"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _slug(texte: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", texte.lower().encode("ascii", "ignore").decode()).strip("-")
    return s[:40] or "musique"


class CreationMusiqueDialog(QDialog):
    def __init__(self, parent=None, duree: float = 60.0):
        super().__init__(parent)
        self.setMinimumWidth(680)
        self.task: Tache | None = None
        self.fichier: str | None = None     # dernière musique créée
        self.ajoutee: str | None = None     # musique à ajouter au montage
        self.graine = -1
        layout = _dialog_frame(self, "Créer une musique de fond", "Une IA compose une musique instrumentale (sans "
                               "paroles) sur cet ordinateur, gratuitement et hors ligne : Stable Audio 3, "
                               "Powered by Stability AI. Rien n'est envoyé sur Internet.", "sparkle")
        self.pages = QStackedWidget()
        self.pages.addWidget(self._page_installer())
        self.pages.addWidget(self._page_creer(duree))
        layout.addWidget(self.pages)
        self.progress = Progression()
        self.progress.hide()
        self.progress.annuler.connect(lambda: self.task and self.task.stop.set())
        layout.addWidget(self.progress)
        bas = QHBoxLayout()
        bas.addStretch()
        self.add_btn = button("Ajouter au montage", icon_name="plus", kind="primary")
        self.add_btn.setEnabled(False)
        self.add_btn.clicked.connect(self._ajouter)
        bas.addWidget(self.add_btn)
        fermer = button("Fermer", kind="ghost")
        fermer.clicked.connect(self.reject)
        bas.addWidget(fermer)
        layout.addLayout(bas)
        self.player = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.player.setAudioOutput(self.output)
        self.player.playbackStateChanged.connect(self._etat_lecture)
        self.pages.setCurrentIndex(1 if MI.installe() else 0)

    # ------------------------------------------------------------ installation
    def _page_installer(self) -> QWidget:
        w = QWidget()
        c = QVBoxLayout(w)
        c.setContentsMargins(0, 0, 0, 0)
        c.setSpacing(10)
        carte = QFrame()
        carte.setObjectName("card")
        v = QVBoxLayout(carte)
        v.setContentsMargins(16, 14, 16, 14)
        v.addWidget(label("Le moteur de musique s'installe une seule fois", "h3"))
        gpu = engine._cuda_available()
        m = MI.modele_conseille()
        v.addWidget(label(
            ("Carte graphique NVIDIA détectée : le logiciel installera Stable Audio 3 Medium, le meilleur modèle "
             "téléchargeable pour la musique instrumentale (quelques secondes par musique)."
             if gpu else
             "Pas de carte graphique NVIDIA détectée : le logiciel installera Stable Audio 3 Small-Music, plus léger, "
             "qui tourne sur le processeur (environ une minute par musique).")
            + f"\n\nEnviron {MI.TAILLE_GO[m]} Go à télécharger (Python, PyTorch, modèle). Compte 15 à 45 minutes "
            "selon ta connexion. Ensuite, tout fonctionne hors ligne.\n\n" + MI.LICENCE, "muted", True))
        c.addWidget(carte)
        cle_box = QFrame()
        cle_box.setObjectName("card")
        k = QVBoxLayout(cle_box)
        k.setContentsMargins(16, 12, 16, 12)
        k.addWidget(label("Clé d'accès Hugging Face", "h3"))
        k.addWidget(label(
            f"Le modèle est gratuit mais son téléchargement est réservé aux personnes qui ont accepté sa licence. "
            f"1) Connecte-toi sur huggingface.co et accepte la licence sur la page du modèle : {MI.PAGES_LICENCE[m]}  "
            "2) Crée une clé « Lecture seule » sur huggingface.co/settings/tokens  3) Colle-la ici. "
            "Elle reste sur cet ordinateur et ne sert qu'au téléchargement.", "muted", True))
        self.cle = QLineEdit(MI.cle())
        self.cle.setEchoMode(QLineEdit.Password)
        self.cle.setPlaceholderText("hf_…")
        self.cle.setAccessibleName("Clé d'accès Hugging Face")
        k.addWidget(self.cle)
        c.addWidget(cle_box)
        r = QHBoxLayout()
        r.addStretch()
        self.install_btn = button("Installer le moteur de musique", icon_name="download", kind="amber")
        self.install_btn.clicked.connect(self.installer)
        r.addWidget(self.install_btn)
        c.addLayout(r)
        return w

    def installer(self):
        valeur = self.cle.text().strip()
        if not valeur.startswith("hf_"):
            QMessageBox.information(self, "Musique", "Colle d'abord ta clé d'accès Hugging Face (elle commence par hf_).")
            return
        MI.enregistrer_cle(valeur)
        self.install_btn.setEnabled(False)

        def fini(_):
            self.install_btn.setEnabled(True)
            if MI.installe():
                self.duree.setMaximum(MI.duree_max())
                self.pages.setCurrentIndex(1)

        self._lancer(lambda p, c: MI.installer(p, c), fini, "Préparation de l'installation…",
                     echec=lambda: self.install_btn.setEnabled(True))

    # ------------------------------------------------------------ création
    def _page_creer(self, duree: float) -> QWidget:
        w = QWidget()
        c = QVBoxLayout(w)
        c.setContentsMargins(0, 0, 0, 0)
        c.setSpacing(12)
        self.style = QComboBox()
        for nom in MI.STYLES:
            self.style.addItem(nom)
        self.style.addItem("Personnalisé (ma description seulement)")
        self.style.setAccessibleName("Style de musique")
        c.addLayout(_field("Style", self.style))
        self.precision = QLineEdit()
        self.precision.setPlaceholderText("Facultatif, de préférence en anglais : ex. « with soft cello, autumn mood »")
        self.precision.setAccessibleName("Précisions sur la musique")
        c.addLayout(_field("Précisions", self.precision,
                           "Instruments, ambiance, époque… L'IA comprend mieux l'anglais, mais le français marche aussi."))
        r = QHBoxLayout()
        self.duree = QDoubleSpinBox()
        self.duree.setRange(10, MI.duree_max())
        self.duree.setDecimals(0)
        self.duree.setSingleStep(10)
        self.duree.setSuffix(" s")
        self.duree.setValue(max(10, min(MI.duree_max(), round(duree))))
        self.duree.setAccessibleName("Durée de la musique")
        self.duree.setFixedWidth(120)
        r.addLayout(_field("Durée", self.duree, "Dans le montage, elle peut se répéter en boucle."))
        r.addStretch()
        col = QVBoxLayout()
        col.addStretch()
        rb = QHBoxLayout()
        self.creer_btn = button("Créer la musique", icon_name="sparkle", kind="primary")
        self.creer_btn.clicked.connect(lambda: self.creer(nouvelle=True))
        rb.addWidget(self.creer_btn)
        col.addLayout(rb)
        r.addLayout(col)
        c.addLayout(r)
        self.resultat = QFrame()
        self.resultat.setObjectName("card")
        h = QHBoxLayout(self.resultat)
        h.setContentsMargins(14, 10, 14, 10)
        self.play_btn = button("Écouter", icon_name="play")
        self.play_btn.clicked.connect(self._lecture)
        h.addWidget(self.play_btn)
        self.res_lbl = label("", "muted", True)
        h.addWidget(self.res_lbl, 1)
        autre = button("Une autre version", icon_name="refresh", kind="ghost")
        autre.setToolTip("Même style, autre composition")
        autre.clicked.connect(lambda: self.creer(nouvelle=True))
        h.addWidget(autre)
        self.resultat.hide()
        c.addWidget(self.resultat)
        supp = button("Supprimer le moteur de musique (libère la place sur le disque)", icon_name="trash", kind="ghost")
        supp.clicked.connect(self._supprimer)
        c.addWidget(supp, 0, Qt.AlignLeft)
        return w

    def description(self) -> str:
        base = MI.STYLES.get(self.style.currentText(), "")
        extra = self.precision.text().strip()
        texte = ", ".join(x for x in (base, extra) if x)
        return texte or "calm instrumental background music"

    def creer(self, nouvelle: bool = True):
        if self.task and self.task.isRunning():
            return
        self.player.stop()
        self.player.setSource(QUrl())
        nom = f"{time.strftime('%Y%m%d-%H%M%S')}-{_slug(self.style.currentText())}.wav"
        sortie = dossier_musiques() / nom
        desc, duree = self.description(), self.duree.value()
        self.creer_btn.setEnabled(False)
        t0 = time.time()

        def fini(_):
            self.creer_btn.setEnabled(True)
            self.fichier = str(sortie)
            self.resultat.show()
            self.res_lbl.setText(f"{sortie.name}\nCréée en {time.time() - t0:.0f} s · enregistrée dans "
                                 f"{dossier_musiques()}")
            self.add_btn.setEnabled(True)
            self._lecture()

        self._lancer(lambda p, c: MI.creer(desc, duree, sortie, p, c), fini, "Préparation de la création…",
                     echec=lambda: self.creer_btn.setEnabled(True))

    def _lecture(self):
        if not self.fichier:
            return
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
            return
        if self.player.source() != QUrl.fromLocalFile(self.fichier):
            self.player.setSource(QUrl.fromLocalFile(self.fichier))
        self.player.play()

    def _etat_lecture(self, state):
        playing = state == QMediaPlayer.PlayingState
        self.play_btn.setText("Pause" if playing else "Écouter")
        self.play_btn.setIcon(icon("pause" if playing else "play", "#e6e1ff", 18))

    def _ajouter(self):
        if self.fichier:
            self.ajoutee = self.fichier
            self.accept()

    def _supprimer(self):
        if QMessageBox.question(self, "Moteur de musique", "Supprimer le moteur de musique et son modèle ? "
                                "Les musiques déjà créées sont gardées.") != QMessageBox.Yes:
            return
        self.player.stop()
        self.player.setSource(QUrl())
        MI.supprimer()
        self.pages.setCurrentIndex(0)

    # ------------------------------------------------------------ tâche de fond
    def _lancer(self, fn, fini, texte, echec=None):
        self.task = Tache(fn, self)
        self.progress.demarrer(texte)
        self.task.progress.connect(self.progress.maj)

        def ok(r):
            self.progress.hide()
            fini(r)

        def ko(msg):
            self.progress.hide()
            if echec:
                echec()
            QMessageBox.warning(self, "Musique", msg)

        def stop():
            self.progress.hide()
            if echec:
                echec()

        self.task.done.connect(ok)
        self.task.failed.connect(ko)
        self.task.cancelled.connect(stop)
        self.task.start()

    def done(self, result):
        self.player.stop()
        self.player.setSource(QUrl())
        if self.task and self.task.isRunning():
            self.task.stop.set()
            self.task.wait(5000)
        super().done(result)
