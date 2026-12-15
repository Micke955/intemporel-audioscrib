"""Fenêtre principale d'IntemporelAudioScrib."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QSettings, QSize, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect,
    QApplication, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu,
    QMessageBox, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from .. import APP_NAME, __version__, engine
from ..exporters import EXPORTERS
from ..library import Library
from ..model import PROJECT_SUFFIX, Project, format_time
from . import theme
from .dialogs import (
    BookExportDialog, ExportOptionsDialog, FindReplaceDialog, ProgressDialog, QueueDialog, SpeakerCountDialog,
    SpeakersDialog, TranscribeDialog,
)
from .editor import Editor, initials
from .pages import HomePage, PersonPage, clear, search_field
from .player import PlayerBar
from .widgets import Avatar, ShareBar, button, icon, label

AUDIO_FILTER = (
    "Enregistrements (*.mp3 *.wav *.m4a *.aac *.ogg *.opus *.flac *.wma *.amr *.3gp "
    "*.mp4 *.mov *.mkv *.avi *.webm);;Tous les fichiers (*.*)"
)
PROJECT_FILTER = f"Transcriptions {APP_NAME} (*{PROJECT_SUFFIX})"
AUTOSAVE_MS = 60_000


def default_project_path(audio_path: str) -> str:
    base = Path(audio_path).with_suffix(PROJECT_SUFFIX)
    n = 2
    while base.exists():
        base = Path(audio_path).with_name(f"{Path(audio_path).stem} ({n}){PROJECT_SUFFIX}")
        n += 1
    return str(base)


class Background(QThread):
    """Calcul en arrière-plan (forme d'onde) sans bloquer l'interface."""

    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn())
        except Exception as exc:
            self.failed.emit(str(exc))


class TopBar(QFrame):
    home = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("header")
        self.setFixedHeight(64)
        logo = QPushButton()
        logo.setIcon(icon("wave", theme.ACCENT, 18))
        logo.setIconSize(QSize(18, 18))
        logo.setFixedSize(36, 36)
        logo.setStyleSheet(f"background:{theme.ACCENT_BG}; border:1px solid {theme.ACCENT_LINE}; border-radius:2px;")
        logo.setCursor(Qt.PointingHandCursor)
        logo.setToolTip("Accueil")
        logo.clicked.connect(self.home)
        brand = QLabel(f'Intemporel<span style="color:{theme.VIOLET_SOFT}">Audio</span>Scrib')
        brand.setObjectName("brand")
        brand.setTextFormat(Qt.RichText)
        self.crumb = label("", "muted")
        badge = QLabel("100 % local · rien ne quitte ton ordinateur")
        badge.setObjectName("badge")
        badge.setFixedHeight(28)
        row = QHBoxLayout(self)
        row.setContentsMargins(24, 0, 24, 0)
        row.setSpacing(14)
        row.addWidget(logo)
        row.addWidget(brand)
        row.addSpacing(10)
        row.addWidget(self.crumb, 1)
        row.addWidget(badge, 0, Qt.AlignVCenter)


class EditorPage(QWidget):
    """En-tête de la séance, barre des intervenants et thèmes, répliques, lecteur."""

    def __init__(self, window: "MainWindow"):
        super().__init__()
        self.setObjectName("page")
        self.window = window
        self.player = PlayerBar()
        self.editor = Editor()

        header = QFrame()
        header.setObjectName("header")
        header.setFixedHeight(68)
        self.back_btn = button("Retour", icon_name="back", kind="flat")
        self.back_btn.clicked.connect(window.go_back)
        self.title = QLineEdit()
        self.title.setStyleSheet(f"font-family:'{theme.title_family()}'; font-size:14pt; font-weight:600; "
                                 "background:transparent; border:1px solid transparent; padding:2px 6px;")
        self.title.setToolTip("Titre de la séance (clic pour modifier)")
        self.title.editingFinished.connect(self._rename_session)
        self.status = label("", "muted")
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(self.title)
        titles.addWidget(self.status)
        self.search = search_field("Rechercher…  (Ctrl+F)")
        self.search.setFixedWidth(260)
        self.search.returnPressed.connect(lambda: self.editor.find_next(self.search.text()))
        self.person_btn = button("Ranger chez…", icon_name="users")
        self.person_btn.clicked.connect(window.assign_person)
        self.export_btn = button("Exporter", icon_name="download", kind="amber")
        self.export_btn.clicked.connect(self._export_menu)
        hr = QHBoxLayout(header)
        hr.setContentsMargins(20, 0, 24, 0)
        hr.setSpacing(12)
        hr.addWidget(self.back_btn)
        hr.addLayout(titles, 1)
        hr.addWidget(self.search)
        hr.addWidget(self.person_btn)
        hr.addWidget(self.export_btn)

        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(300)
        sc = QVBoxLayout(side)
        sc.setContentsMargins(20, 22, 20, 20)
        sc.setSpacing(12)
        top = QHBoxLayout()
        top.addWidget(label("INTERVENANTS", "section"))
        top.addStretch()
        manage = button("Gérer", kind="flat")
        manage.setMinimumHeight(28)
        manage.clicked.connect(window.edit_speakers)
        top.addWidget(manage)
        sc.addLayout(top)
        self.speakers_col = QVBoxLayout()
        self.speakers_col.setSpacing(8)
        sc.addLayout(self.speakers_col)
        redo = button("Refaire la séparation des voix", icon_name="refresh", kind="ghost")
        redo.clicked.connect(window.rediarize)
        sc.addWidget(redo)
        sc.addSpacing(10)
        doubt_row = QHBoxLayout()
        doubt_row.addWidget(label("MOTS À VÉRIFIER", "section"))
        doubt_row.addStretch()
        self.doubt_count = label("", "badge")
        doubt_row.addWidget(self.doubt_count)
        sc.addLayout(doubt_row)
        self.doubt_btn = button("Mot suivant  (F3)", icon_name="search", kind="ghost")
        self.doubt_btn.setToolTip("Sélectionne le prochain mot mal entendu et le fait écouter. F4 : il est juste, suivant.")
        self.doubt_btn.clicked.connect(lambda: window._doubt("next"))
        sc.addWidget(self.doubt_btn)
        self.doubt_hint = label("", "muted", True)
        sc.addWidget(self.doubt_hint)
        sc.addSpacing(6)
        sc.addWidget(label("THÈMES & CITATIONS", "section"))
        self.themes_col = QVBoxLayout()
        self.themes_col.setSpacing(4)
        sc.addLayout(self.themes_col)
        sc.addStretch()
        safe = QLabel("Traité sur cet ordinateur")
        safe.setStyleSheet(f"color:{theme.AMBER}; font-size:9pt; font-weight:600;")
        sc.addWidget(safe)

        middle = QHBoxLayout()
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(0)
        middle.addWidget(side)
        middle.addWidget(self.editor, 1)

        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addWidget(header)
        col.addLayout(middle, 1)
        col.addWidget(self.player)

        self.editor.tags_changed.connect(self.refresh_sidebar)
        self.editor.speakers_visibility_changed.connect(self.refresh_sidebar)
        self.player.follow.toggled.connect(lambda on: setattr(self.editor, "follow", on))

    def _rename_session(self):
        p = self.window.project
        if p is not None and self.title.text().strip() and self.title.text().strip() != p.display_title():
            p.title = self.title.text().strip()
            self.window._mark_dirty()

    def _export_menu(self):
        menu = QMenu(self)
        for suffix, (lab, _) in EXPORTERS.items():
            menu.addAction(f"{lab} ({suffix})", lambda s=suffix: self.window.export(s))
        menu.addSeparator()
        menu.addAction("Manuscrit de cette séance…", lambda: self.window.export_book_current("manuscript"))
        menu.addAction("Passages par thème…", lambda: self.window.export_book_current("themes"))
        menu.addAction("Citations ★…", lambda: self.window.export_book_current("quotes"))
        menu.addSeparator()
        menu.addAction("Audio original…", lambda: self.window.export_audio("original"))
        a = menu.addAction("Audio nettoyé (.wav)…", lambda: self.window.export_audio("nettoye"))
        a.setEnabled(self.window.cleaned_path() is not None)
        menu.addAction("Montage audio (couper, musique)…", self.window.open_montage)
        menu.exec(self.export_btn.mapToGlobal(self.export_btn.rect().bottomLeft()))

    def refresh_header(self):
        w = self.window
        p = w.project
        if p is None:
            return
        self.title.setText(p.display_title())
        person = w.library.person_of(w.project_path) if w.project_path else None
        state = "modifications non enregistrées" if w.dirty else "enregistré"
        extra = "   ·   écoute de l'audio nettoyé" if self.player.enhance.isChecked() else ""
        self.status.setText("   ·   ".join([person.name if person else "non rangée", format_time(p.duration), state]) + extra)
        self.person_btn.setText(f"Chez {person.name}" if person else "Ranger chez…")
        self.back_btn.setText(person.name if person else "Accueil")

    def refresh_sidebar(self):
        p = self.window.project
        if p is None:
            return
        clear(self.speakers_col)
        totals = {sid: 0.0 for sid in p.speaker_ids()}
        counts = {sid: 0 for sid in totals}
        for t in p.turns:
            totals[t.speaker] = totals.get(t.speaker, 0.0) + (t.end - t.start)
            counts[t.speaker] = counts.get(t.speaker, 0) + 1
        whole = sum(totals.values()) or 1.0
        for sid in p.speaker_ids():
            card = QFrame()
            card.setObjectName("card")
            v = QVBoxLayout(card)
            v.setContentsMargins(14, 12, 14, 12)
            v.setSpacing(8)
            row = QHBoxLayout()
            row.setSpacing(10)
            color = p.speaker_color(sid)
            name = p.speaker_name(sid)
            row.addWidget(Avatar(initials(name), color, 32))
            texts = QVBoxLayout()
            texts.setSpacing(0)
            texts.addWidget(label(name, "h3"))
            share = totals.get(sid, 0) / whole
            texts.addWidget(label(f"{counts.get(sid, 0)} répliques · {round(share * 100)} %", "muted"))
            row.addLayout(texts, 1)
            hidden = sid in self.editor.hidden_speakers
            eye = QPushButton()
            eye.setObjectName("tinyAction")
            eye.setCursor(Qt.PointingHandCursor)
            eye.setIcon(icon("eye_off" if hidden else "eye", "#5E626B" if hidden else theme.MUTED, 18))
            eye.setToolTip(f"Réafficher les répliques de {name}" if hidden else
                           f"Cacher les répliques de {name} dans l'éditeur (rien n'est supprimé)")
            eye.setAccessibleName(f"{'Réafficher' if hidden else 'Cacher'} {name}")
            eye.clicked.connect(lambda _=False, s=sid, h=hidden: self.editor.set_speaker_hidden(s, not h))
            row.addWidget(eye)
            v.addLayout(row)
            v.addWidget(ShareBar(share, color))
            if hidden:
                v.addWidget(label("Caché dans l'éditeur", "muted"))
                fx = QGraphicsOpacityEffect(card)
                fx.setOpacity(0.55)
                card.setGraphicsEffect(fx)
            self.speakers_col.addWidget(card)

        clear(self.themes_col)
        tag_counts: dict[str, int] = {}
        for t in p.turns:
            for tag in t.tags:
                tag_counts[tag] = tag_counts.get(tag, 0) + 1
        stars = sum(1 for t in p.turns if t.star)
        current = (self.editor.filter_theme, self.editor.filter_star)

        def add(text, active, slot):
            b = QPushButton(text)
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setChecked(active)
            b.setMinimumHeight(34)
            b.setStyleSheet("text-align:left; padding:6px 12px;")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(slot)
            self.themes_col.addWidget(b)

        add(f"Tout afficher  ({len(p.turns)})", current == (None, False), lambda: self._filter(None, False))
        add(f"★  Citations  ({stars})", current == (None, True), lambda: self._filter(None, True))
        for tag in sorted(tag_counts, key=lambda x: (-tag_counts[x], x)):
            add(f"#{tag}  ({tag_counts[tag]})", current == (tag, False), lambda _=False, t=tag: self._filter(t, False))
        if not tag_counts:
            self.themes_col.addWidget(label("Range les passages dans des thèmes avec « + Thème » sous chaque réplique.", "muted", True))

    def refresh_doubt(self):
        p = self.window.project
        if p is None:
            return
        n = self.editor.doubtful_count()
        has_probs = any(w.prob < 1.0 for t in p.turns for w in t.words) or n
        self.doubt_count.setText(str(n))
        self.doubt_btn.setEnabled(n > 0)
        if n:
            self.doubt_hint.setText("Soulignés en orange dans le texte. Corrige-les, ou F4 s'ils sont justes.")
        elif has_probs:
            self.doubt_hint.setText("Tout est vérifié.")
        else:
            self.doubt_hint.setText("Disponible pour les transcriptions faites avec la version 0.4 ou plus.")

    def _filter(self, tag, star):
        self.editor.set_filter(tag, star)
        self.refresh_sidebar()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QSettings(APP_NAME, APP_NAME)
        self.library = Library(engine.data_dir() / "bibliotheque.json")
        self.project: Project | None = None
        self.project_path: str | None = None
        self.dirty = False
        self._threads: list[QThread] = []

        self.topbar = TopBar()
        self.topbar.home.connect(self.go_home)
        self.home = HomePage(self.library, self._recent)
        self.person_page = PersonPage(self.library)
        self.editor_page = EditorPage(self)
        self.editor = self.editor_page.editor
        self.player = self.editor_page.player
        self.editor.themes = lambda: self.library.themes
        self.editor.theme_added.connect(self.library.add_theme)

        self.stack = QStackedWidget()
        for page in (self.home, self.person_page, self.editor_page):
            self.stack.addWidget(page)
        central = QWidget()
        col = QVBoxLayout(central)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addWidget(self.topbar)
        col.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        h = self.home
        h.transcribe_files.connect(self.transcribe_files)
        h.browse_audio.connect(lambda: self.new_transcription())
        h.open_project_dialog.connect(self.open_project_dialog)
        h.open_queue.connect(lambda: self.open_queue())
        h.open_person.connect(self.show_person)
        h.open_project.connect(self.open_project)
        h.open_hit.connect(self.open_hit)
        h.new_person.connect(self.new_person)
        h.forget.connect(lambda path: self.forget(path, ask=True))
        pp = self.person_page
        pp.back.connect(self.go_home)
        pp.open_project.connect(self.open_project)
        pp.transcribe_for.connect(lambda pid: self.new_transcription(pid))
        pp.attach_existing.connect(self.attach_existing)
        pp.queue_for.connect(lambda pid: self.open_queue(person_id=pid))
        pp.export_book.connect(self.export_book_person)
        pp.changed.connect(self.home.refresh)
        pp.forget.connect(lambda path: self.forget(path, ask=False))

        self.player.position_changed.connect(self.editor.set_time)
        self.player.enhance_toggled.connect(self.toggle_enhance)
        self.player.cleaning_requested.connect(self.open_cleaning)
        self.player.wave.selected.connect(self.open_attenuation)
        self.player.wave.context.connect(self._wave_menu)
        self.editor.seek_requested.connect(self.player.play_from)
        self.editor.listen_requested.connect(self._listen)
        self.editor.history_changed.connect(self._update_undo)
        self.editor.modified.connect(self.editor_page.refresh_doubt)
        self.editor.show_doubtful = self.a_show_doubt.isChecked() if hasattr(self, "a_show_doubt") else True
        self.editor.modified.connect(self._mark_dirty)
        self.editor.rename_requested.connect(self.edit_speakers)

        self._build_menus()
        self._shortcuts()
        self.autosave = QTimer(self)
        self.autosave.timeout.connect(self._autosave)
        self.autosave.start(AUTOSAVE_MS)
        self.resize(1440, 900)
        self._update_title()

    # ---------------------------------------------------------------- menus
    # Raccourcis modifiables : identifiant -> (libellé, touche par défaut). Les autres
    # (Ctrl+Entrée, Alt+↓/↑, Ctrl+Z/Y…) sont propres à la zone de texte et restent fixes.
    RACCOURCIS_DEFAUT = {
        "nouvelle": ("Transcrire un enregistrement", "Ctrl+N"),
        "ouvrir": ("Ouvrir une transcription", "Ctrl+O"),
        "enregistrer": ("Enregistrer", "Ctrl+S"),
        "enregistrer_sous": ("Enregistrer sous", "Ctrl+Shift+S"),
        "accueil": ("Revenir à l'accueil", "Ctrl+Home"),
        "rechercher": ("Rechercher dans la séance", "Ctrl+F"),
        "remplacer": ("Rechercher et remplacer", "Ctrl+H"),
        "intervenants": ("Renommer ou regrouper les intervenants", "Ctrl+I"),
        "mot_suivant": ("Mot à vérifier suivant", "F3"),
        "mot_precedent": ("Mot à vérifier précédent", "Shift+F3"),
        "mot_juste": ("Ce mot est juste, passer au suivant", "F4"),
        "inaudible": ("Insérer [inaudible] à l'heure de lecture", "Ctrl+Shift+I"),
        "lecture": ("Lecture / pause", "Esc"),
        "lecture2": ("Lecture / pause (autre touche)", "Ctrl+Space"),
        "reculer": ("Reculer de 3 secondes", "F1"),
        "avancer": ("Avancer de 3 secondes", "F2"),
        "reecouter": ("Réécouter la réplique en cours", "F5"),
        "ralenti": ("Ralenti (× 0,75) / vitesse normale", "F6"),
        "avant_apres": ("Audio nettoyé / original", "Ctrl+B"),
        "nettoyage": ("Nettoyage audio", "Ctrl+L"),
        "attenuer": ("Atténuer un passage (toux, bruit)", "Ctrl+K"),
        "montage": ("Montage audio (couper, musique de fond)", "Ctrl+M"),
        "raccourcis": ("Lexique des raccourcis", "Ctrl+/"),
        "maintien": ("Pédale : lecture tant que la touche est enfoncée", ""),
    }

    def raccourci(self, sid: str) -> str:
        """Touche actuelle (réglée par l'utilisateur, sinon par défaut), au format portable."""
        value = self.settings.value(f"raccourcis/{sid}", None)
        return self.RACCOURCIS_DEFAUT[sid][1] if value is None else str(value)

    def _build_menus(self):
        self._sid_actions: dict[str, QAction] = {}
        self._sid_shortcuts: dict[str, QShortcut] = {}
        file_menu = self.menuBar().addMenu("&Fichier")
        self._action(file_menu, "Transcrire un enregistrement…", lambda: self.new_transcription(), sid="nouvelle")
        self._action(file_menu, "File d'attente de nuit…", lambda: self.open_queue())
        self._action(file_menu, "Ouvrir une transcription…", self.open_project_dialog, sid="ouvrir")
        file_menu.addSeparator()
        self.a_save = self._action(file_menu, "Enregistrer", self.save, sid="enregistrer")
        self.a_save_as = self._action(file_menu, "Enregistrer sous…", self.save_as, sid="enregistrer_sous")
        export_menu = file_menu.addMenu("Exporter")
        self.export_actions = []
        for suffix, (lab, _) in EXPORTERS.items():
            self.export_actions.append(self._action(export_menu, f"{lab} ({suffix})…", lambda _=False, s=suffix: self.export(s)))
        export_menu.addSeparator()
        for kind, text in (("manuscript", "Manuscrit…"), ("themes", "Passages par thème…"), ("quotes", "Citations…")):
            self.export_actions.append(self._action(export_menu, text, lambda _=False, k=kind: self.export_book_current(k)))
        export_menu.addSeparator()
        self.export_actions.append(self._action(export_menu, "Audio original…", lambda: self.export_audio("original")))
        self.export_actions.append(self._action(export_menu, "Audio nettoyé (.wav)…", lambda: self.export_audio("nettoye")))
        file_menu.addSeparator()
        self._action(file_menu, "Accueil", self.go_home, sid="accueil")
        self._action(file_menu, "Quitter", self.close, QKeySequence.Quit)

        edit_menu = self.menuBar().addMenu("&Édition")
        self.a_undo = self._action(edit_menu, "Annuler", lambda: self._undo(False), QKeySequence("Ctrl+Z"))
        self.a_redo = self._action(edit_menu, "Rétablir", lambda: self._undo(True), QKeySequence("Ctrl+Y"))
        edit_menu.addSeparator()
        self.a_next_doubt = self._action(edit_menu, "Mot à vérifier suivant", lambda: self._doubt("next"), sid="mot_suivant")
        self.a_prev_doubt = self._action(edit_menu, "Mot à vérifier précédent", lambda: self._doubt("prev"), sid="mot_precedent")
        self.a_ok_doubt = self._action(edit_menu, "Ce mot est juste, passer au suivant", lambda: self._doubt("ok"), sid="mot_juste")
        self.a_show_doubt = self._action(edit_menu, "Souligner les mots à vérifier", self._toggle_doubt)
        self.a_show_doubt.setCheckable(True)
        self.a_show_doubt.setChecked(self.settings.value("souligner_douteux", True, type=bool))
        self.a_spell = self._action(edit_menu, "Vérifier l'orthographe (souligné en rouge)", self._toggle_spell)
        self.a_spell.setCheckable(True)
        self.a_spell.setChecked(self.settings.value("orthographe", True, type=bool))
        self.a_inaudible = self._action(edit_menu, "Insérer [inaudible] à l'heure de lecture", self.insert_inaudible, sid="inaudible")
        edit_menu.addSeparator()
        self.a_find = self._action(edit_menu, "Rechercher et remplacer…", self.find_replace, sid="remplacer")
        self._action(edit_menu, "Rechercher…", lambda: self.project and self.editor_page.search.setFocus(), sid="rechercher")
        edit_menu.addSeparator()
        self.a_split = self._action(edit_menu, "Couper la réplique au curseur\tCtrl+Entrée", self._split)
        self.a_merge = self._action(edit_menu, "Fusionner avec la réplique suivante\tCtrl+Maj+Entrée", self._merge)

        speakers_menu = self.menuBar().addMenu("&Intervenants")
        self.a_speakers = self._action(speakers_menu, "Renommer ou regrouper les intervenants…", self.edit_speakers, sid="intervenants")
        self.a_rediarize = self._action(speakers_menu, "Refaire la séparation des intervenants…", self.rediarize)

        play_menu = self.menuBar().addMenu("&Lecture")
        # touches de lecture : actives seulement dans l'éditeur (pas dans les fenêtres de réglage)
        self._play_action(play_menu, "Lecture / pause", self.player.toggle, "lecture")
        self._play_action(None, "Lecture / pause", self.player.toggle, "lecture2")
        self._play_action(play_menu, "Reculer de 3 secondes", lambda: self.player.skip(-3), "reculer")
        self._play_action(play_menu, "Avancer de 3 secondes", lambda: self.player.skip(3), "avancer")
        self._play_action(play_menu, "Réécouter la réplique en cours", self.replay_turn, "reecouter")
        self._play_action(play_menu, "Ralenti (× 0,75) / vitesse normale", self.toggle_slow, "ralenti")
        play_menu.addSeparator()
        self._action(play_menu, "Audio nettoyé / original (avant / après)", lambda: self.player.enhance.toggle(), sid="avant_apres")
        self.a_cleaning = self._action(play_menu, "Nettoyage audio…", self.open_cleaning, sid="nettoyage")
        self.a_attenuer = self._action(play_menu, "Atténuer un passage (toux, bruit)…",
                                       lambda: self.open_attenuation(self.player.position() - 2, self.player.position() + 2),
                                       sid="attenuer")
        self.a_montage = self._action(play_menu, "Montage audio (couper, musique de fond)…", self.open_montage,
                                      sid="montage")

        help_menu = self.menuBar().addMenu("&Aide")
        self._action(help_menu, "Modules d'IA (nettoyage audio)…", self.open_modules)
        self._action(help_menu, "Raccourcis clavier…", self.show_shortcuts, sid="raccourcis")
        self._action(help_menu, "Personnaliser les raccourcis et la pédale…", self.customize_shortcuts)
        self._action(help_menu, "Ouvrir le journal de diagnostic", self.open_log)
        self._action(help_menu, f"À propos de {APP_NAME}", self.show_about)
        self._update_actions()

    def _action(self, menu, text, slot, shortcut=None, sid=None):
        action = QAction(text, self)
        if sid:
            self._sid_actions[sid] = action
            action.setShortcut(QKeySequence(self.raccourci(sid)))
        elif shortcut is not None:
            action.setShortcut(shortcut)
        action.triggered.connect(slot)
        menu.addAction(action)
        return action

    def _play_action(self, menu, text, slot, sid):
        sc = QShortcut(QKeySequence(self.raccourci(sid)), self)
        sc.setContext(Qt.WindowShortcut)
        sc.activated.connect(lambda s=slot: self.project and self.stack.currentWidget() is self.editor_page and s())
        self._sid_shortcuts[sid] = sc
        if menu is not None:
            action = QAction(text, self)
            action.triggered.connect(lambda s=slot: self.project and s())
            menu.addAction(action)
            self._sid_actions[sid + ":menu"] = action
        self._label_play(sid)

    def _label_play(self, sid):
        action = self._sid_actions.get(sid + ":menu")
        if action is not None:
            keys = QKeySequence(self.raccourci(sid)).toString(QKeySequence.NativeText)
            action.setText(self.RACCOURCIS_DEFAUT[sid][0] + (f"\t{keys}" if keys else ""))

    def apply_shortcuts(self):
        """Applique les touches réglées par l'utilisateur."""
        for sid, action in self._sid_actions.items():
            if ":" not in sid:
                action.setShortcut(QKeySequence(self.raccourci(sid)))
        for sid, sc in self._sid_shortcuts.items():
            sc.setKey(QKeySequence(self.raccourci(sid)))
            self._label_play(sid)
        self._hold_key = QKeySequence(self.raccourci("maintien"))

    def _shortcuts(self):
        self._hold_key = QKeySequence(self.raccourci("maintien"))
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, obj, event):
        """Pédale de transcription (ou touche) « maintenir pour écouter » : la lecture dure
        tant que la touche est enfoncée et s'arrête au relâchement."""
        et = event.type()
        if et in (QEvent.KeyPress, QEvent.KeyRelease) and not self._hold_key.isEmpty() \
                and QApplication.activeModalWidget() is None:
            combo = self._hold_key[0]
            if event.key() == combo.key() and event.modifiers() == combo.keyboardModifiers():
                if not event.isAutoRepeat() and self.project and self.stack.currentWidget() is self.editor_page:
                    if et == QEvent.KeyPress and not self.player.is_playing():
                        self.player.toggle()  # reprend une seconde avant, comme Échap
                    elif et == QEvent.KeyRelease and self.player.is_playing():
                        self.player.pause()
                return True
        return super().eventFilter(obj, event)

    def _update_actions(self):
        has = self.project is not None
        for a in [self.a_save, self.a_save_as, self.a_find, self.a_speakers, self.a_rediarize, self.a_split,
                  self.a_merge, self.a_cleaning, self.a_attenuer, self.a_montage, self.a_next_doubt, self.a_prev_doubt, self.a_ok_doubt,
                  self.a_inaudible,
                  *self.export_actions]:
            a.setEnabled(has)

    def _update_title(self):
        name = self.project.display_title() if self.project else ""
        mark = " •" if self.dirty else ""
        self.setWindowTitle(f"{name}{mark} — {APP_NAME}" if name else APP_NAME)

    def _mark_dirty(self):
        if not self.dirty:
            self.dirty = True
            self._update_title()
        self.editor_page.refresh_header()

    # ---------------------------------------------------------------- navigation
    def go_home(self):
        if not self._leave_editor():
            return
        self.home.refresh()
        self.topbar.crumb.setText("")
        self.stack.setCurrentWidget(self.home)

    def show_person(self, person_id: str):
        if not self._leave_editor():
            return
        person = self.library.get(person_id)
        if not person:
            return
        self.person_page.set_person(person)
        self.topbar.crumb.setText(f"›   {person.name}")
        self.stack.setCurrentWidget(self.person_page)

    def go_back(self):
        person = self.library.person_of(self.project_path) if self.project_path else None
        if person:
            self.show_person(person.id)
        else:
            self.go_home()

    def _leave_editor(self) -> bool:
        if self.stack.currentWidget() is self.editor_page:
            if self.dirty and self.project_path:
                self.save()
            elif not self._confirm_discard():
                return False
            self.player.pause()
        return True

    def new_person(self):
        name, ok = QInputDialog.getText(self, "Nouvelle personne", "Nom de la personne interrogée :")
        if ok and name.strip():
            person = self.library.add_person(name.strip())
            self.home.refresh()
            self.show_person(person.id)

    # ---------------------------------------------------------------- transcriptions
    def _saved_settings(self) -> engine.Settings:
        return engine.Settings(
            language=self.settings.value("language", "fr"),
            quality=self.settings.value("quality", engine.DEFAULT_QUALITY),
            num_speakers=int(self.settings.value("num_speakers", 2)),
        )

    def new_transcription(self, person_id: str | None = None):
        if not self._confirm_discard():
            return
        start_dir = self.settings.value("last_audio_dir", str(Path.home()))
        paths, _ = QFileDialog.getOpenFileNames(self, "Choisir un ou plusieurs enregistrements", start_dir, AUDIO_FILTER)
        if not paths:
            return
        self.settings.setValue("last_audio_dir", str(Path(paths[0]).parent))
        if len(paths) > 1:
            self.open_queue(paths, person_id)
        else:
            self.transcribe_file(paths[0], person_id)

    def transcribe_files(self, paths: list[str]):
        audio = [p for p in paths if os.path.isfile(p)]
        if len(audio) == 1:
            if audio[0].endswith(PROJECT_SUFFIX):
                self.open_project(audio[0])
            else:
                self.transcribe_file(audio[0])
        elif audio:
            self.open_queue(audio)

    def transcribe_file(self, path: str, person_id: str | None = None):
        dialog = TranscribeDialog(path, self, self._saved_settings(), self.library, person_id)
        if dialog.exec() != TranscribeDialog.Accepted:
            return
        s = dialog.settings()
        for key in ("language", "quality", "num_speakers"):
            self.settings.setValue(key, getattr(s, key))
        progress = ProgressDialog(engine.Job(path, s), self)
        progress.exec()
        if progress.project is None:
            if progress.error:
                QMessageBox.warning(self, "Transcription impossible", progress.error)
            return
        project = progress.project
        project.person = dialog.person_id
        project.title = dialog.title.text().strip()
        project.date = dialog.date.text().strip()
        target = default_project_path(path)
        try:
            project.save(target)
            saved = target
        except OSError:
            saved = None
        if saved and dialog.person_id:
            self.library.add_session(dialog.person_id, saved)
        if saved:
            self._remember(saved)
        self.set_project(project, saved)
        if not saved:
            self.dirty = True
            self.editor_page.refresh_header()

    def open_queue(self, files: list[str] | None = None, person_id: str | None = None):
        dialog = QueueDialog(self.library, self._saved_settings(), self, files, person_id)
        dialog.project_ready.connect(lambda path, _pid: self._remember(path))
        dialog.exec()
        self.home.refresh()
        if self.stack.currentWidget() is self.person_page and self.person_page.person:
            self.person_page.refresh_sessions()

    def open_project_dialog(self):
        if not self._confirm_discard():
            return
        start_dir = self.settings.value("last_project_dir", str(Path.home()))
        path, _ = QFileDialog.getOpenFileName(self, "Ouvrir une transcription", start_dir, PROJECT_FILTER)
        if path:
            self.open_project(path)

    def attach_existing(self, person_id: str):
        start_dir = self.settings.value("last_project_dir", str(Path.home()))
        paths, _ = QFileDialog.getOpenFileNames(self, "Ajouter des transcriptions", start_dir, PROJECT_FILTER)
        for p in paths:
            self.library.add_session(person_id, p)
            try:
                project = Project.load(p)
                project.person = person_id
                project.save(p)
            except Exception:
                pass
        if paths:
            self.person_page.refresh_sessions()
            self.home.refresh()

    def open_project(self, path: str) -> bool:
        if not self._leave_editor():
            return False
        try:
            project = Project.load(path)
        except Exception as exc:
            QMessageBox.warning(self, "Ouverture impossible", f"{Path(path).name} : {exc}")
            return False
        if project.audio_path and not os.path.exists(project.audio_path):
            QMessageBox.information(self, "Enregistrement introuvable",
                                    "L'enregistrement audio a été déplacé. Indique où il se trouve pour pouvoir l'écouter.")
            audio, _ = QFileDialog.getOpenFileName(self, "Retrouver l'enregistrement", str(Path(path).parent), AUDIO_FILTER)
            if audio:
                project.audio_path = audio
        self.settings.setValue("last_project_dir", str(Path(path).parent))
        self.set_project(project, path)
        self._remember(path)
        return True

    def open_hit(self, hit):
        same = self.project_path and os.path.normcase(os.path.abspath(self.project_path)) == os.path.normcase(os.path.abspath(hit.project_path))
        if same:
            self.stack.setCurrentWidget(self.editor_page)
        elif not self.open_project(hit.project_path):
            return
        self.editor.focus_turn(hit.turn_index)
        self.player.seek(hit.start)

    def set_project(self, project: Project, path: str | None):
        self.project = project
        self.project_path = path
        self.dirty = False
        self.editor.set_project(project)
        self.editor.set_filter(None, False)
        self.player.enhance.blockSignals(True)
        self.player.enhance.setChecked(False)
        self.player.enhance.blockSignals(False)
        if project.audio_path and os.path.exists(project.audio_path):
            self.player.load(project.audio_path)
            self._load_waveform(project)
        self.player.wave.set_zones(project.attenuations)
        self.editor_page.refresh_header()
        self.editor_page.refresh_sidebar()
        self.editor_page.refresh_doubt()
        self.editor.set_show_doubtful(self.a_show_doubt.isChecked())
        self.editor.set_spellcheck(self.a_spell.isChecked())
        person = self.library.person_of(path) if path else None
        self.topbar.crumb.setText("›   " + (f"{person.name}   ›   " if person else "") + project.display_title())
        self.stack.setCurrentWidget(self.editor_page)
        self._update_actions()
        self._update_title()

    def _load_waveform(self, project: Project):
        from ..audio_tools import waveform

        audio = project.audio_path
        self.player.wave.set_data(None, project.duration, self._color_at)
        job = Background(lambda: waveform(audio), self)
        job.done.connect(lambda peaks: self.project is project and self.player.wave.set_data(peaks, project.duration, self._color_at))
        self._start(job)

    def _color_at(self, t: float) -> str:
        p = self.project
        if not p or not p.turns:
            return theme.VIOLET_SOFT
        i = p.turn_at(t)
        if i < 0:
            return "#2E323B"
        turn = p.turns[i]
        if t > turn.end + 0.5:
            return "#2E323B"
        return p.speaker_color(turn.speaker)

    def _start(self, job: QThread):
        self._threads.append(job)
        job.finished.connect(lambda: job in self._threads and self._threads.remove(job))
        job.start()

    # ----- annuler / mots à vérifier -----
    def _undo(self, redo: bool):
        if not self.project or self.stack.currentWidget() is not self.editor_page:
            return
        label_ = self.editor.redo() if redo else self.editor.undo()
        if label_:
            self.editor.refresh_speakers()
            self.editor_page.refresh_sidebar()
            self._flash(("Rétabli : " if redo else "Annulé : ") + label_)

    def _flash(self, text: str):
        self.editor_page.status.setText(text)
        QTimer.singleShot(3000, self.editor_page.refresh_header)

    def _update_undo(self):
        h = self.editor.history
        self.a_undo.setText(f"Annuler : {h.prochain_annuler}" if h.prochain_annuler else "Annuler")
        self.a_redo.setText(f"Rétablir : {h.prochain_retablir}" if h.prochain_retablir else "Rétablir")
        self.a_undo.setEnabled(bool(h.prochain_annuler))
        self.a_redo.setEnabled(bool(h.prochain_retablir))

    def _doubt(self, what: str):
        if not self.project or self.stack.currentWidget() is not self.editor_page:
            return
        if what == "ok":
            self.editor.validate_and_next()
        elif not self.editor.next_doubtful(backward=what == "prev"):
            self._flash("Aucun mot à vérifier dans cette séance.")
        self.editor_page.refresh_doubt()

    def replay_turn(self):
        i = self.editor.current_index()
        if i < 0:
            i = self.project.turn_at(self.player.position()) if self.project else -1
        if i >= 0:
            self.player.play_from(self.project.turns[i].start)

    def toggle_slow(self):
        target = 1.0 if abs((self.player.speed.currentData() or 1.0) - 0.75) < 0.01 else 0.75
        self.player.speed.setCurrentIndex(self.player.speed.findData(target))
        self._flash("Lecture au ralenti (× 0,75)" if target == 0.75 else "Vitesse normale")

    def insert_inaudible(self):
        if not self.project or self.stack.currentWidget() is not self.editor_page:
            return
        i = self.editor.current_index()
        if i < 0:
            self._flash("Clique d'abord dans le texte, à l'endroit du passage inaudible.")
            return
        card = self.editor.cards[i]
        if not card.text.hasFocus():
            card.text.setFocus()
        marker = f"[inaudible {format_time(self.player.position())}]"
        cursor = card.text.textCursor()
        before = card.text.toPlainText()[:cursor.position()]
        cursor.insertText(("" if not before or before.endswith(" ") else " ") + marker + " ")

    def _toggle_spell(self, on: bool):
        self.settings.setValue("orthographe", on)
        self.editor.set_spellcheck(on)

    def customize_shortcuts(self):
        from .raccourcis import PersonnaliserDialog

        dialog = PersonnaliserDialog(self)
        if dialog.exec() == PersonnaliserDialog.Accepted:
            self.apply_shortcuts()

    def _toggle_doubt(self, on: bool):
        self.settings.setValue("souligner_douteux", on)
        self.editor.set_show_doubtful(on)

    def _listen(self, a: float, b: float):
        """Écoute un passage court (le mot à vérifier avec un peu de contexte) puis s'arrête."""
        self.player.play_from(a)
        if not hasattr(self, "_listen_timer"):
            self._listen_timer = QTimer(self)
            self._listen_timer.setSingleShot(True)
            self._listen_timer.timeout.connect(self.player.pause)
        rate = self.player.speed.currentData() or 1.0
        self._listen_timer.start(int(max(0.4, b - a) / max(rate, 0.25) * 1000) + 200)

    def cleaned_path(self) -> str | None:
        p = self.project
        path = (p.cleaning or {}).get("fichier") if p else None
        return path if path and os.path.exists(path) else None

    def toggle_enhance(self, on: bool):
        """Avant / après : bascule le lecteur entre l'original et la version nettoyée, à la même position."""
        p = self.project
        if not p or not p.audio_path or not os.path.exists(p.audio_path):
            return
        if not on:
            self.player.load(p.audio_path, keep_position=True)
            self.editor_page.refresh_header()
            return
        path = self.cleaned_path()
        if path:
            self.player.load(path, keep_position=True)
            self.editor_page.refresh_header()
            return
        self.player.enhance.blockSignals(True)
        self.player.enhance.setChecked(False)
        self.player.enhance.blockSignals(False)
        if p.cleaning:
            QMessageBox.information(self, "Nettoyage audio", "La version nettoyée n'existe plus sur cet ordinateur "
                                    "(elle a pu être supprimée). Relance le nettoyage pour la recréer.")
        self.open_cleaning()

    def open_cleaning(self):
        p = self.project
        if not p:
            return
        if not (p.audio_path and os.path.exists(p.audio_path)):
            QMessageBox.warning(self, "Nettoyage audio", "L'enregistrement audio est introuvable.")
            return
        from .nettoyage import NettoyageDialog

        self.player.pause()
        dialog = NettoyageDialog(p, self.player.position(), self)
        dialog.applied.connect(self._cleaning_applied)
        dialog.reverted.connect(self._cleaning_reverted)
        dialog.zones_changed.connect(self.apply_zones)
        dialog.exec()

    # ----- montage audio -----
    def open_montage(self):
        p = self.project
        if not p:
            return
        if not (p.audio_path and os.path.exists(p.audio_path)):
            QMessageBox.warning(self, APP_NAME, "L'enregistrement original est introuvable : impossible de faire le montage.")
            return
        from .montage import MontageDialog

        self.player.pause()
        dialog = MontageDialog(self, p)
        self._montage_dialog = dialog
        dialog.exec()
        self._montage_dialog = None

    # ----- passages atténués à la main -----
    def open_attenuation(self, debut: float, fin: float):
        p = self.project
        if not p or not (p.audio_path and os.path.exists(p.audio_path)):
            return
        from .nettoyage import AttenuationDialog

        if fin - debut < 1.0:  # passage trop court pour être choisi précisément : on l'élargit
            mid = (debut + fin) / 2
            debut, fin = mid - 1.5, mid + 1.5
        dialog = AttenuationDialog(p, max(0.0, debut), min(p.duration or fin, fin), self.player, self)
        if dialog.exec() == AttenuationDialog.Accepted and dialog.zones:
            self.apply_zones([list(z) for z in p.attenuations] + [list(z) for z in dialog.zones])

    def _wave_menu(self, t: float, pos):
        p = self.project
        if not p:
            return
        from ..nettoyage.manuel import texte_temps

        menu = QMenu(self)
        for a, b in p.attenuations:
            if a - 0.3 <= t <= b + 0.3:
                menu.addAction(f"Rétablir ce passage ({texte_temps(a)} → {texte_temps(b)})",
                               lambda z=(a, b): self.apply_zones([x for x in p.attenuations if tuple(x) != tuple(z)]))
        menu.addAction(f"Atténuer un bruit vers {texte_temps(t)}…", lambda: self.open_attenuation(t - 2, t + 2))
        menu.addAction("Écouter à partir d'ici", lambda: self.player.play_from(t))
        menu.addSeparator()
        menu.addAction("Nettoyage audio…", self.open_cleaning)
        menu.exec(pos)

    def apply_zones(self, zones: list):
        """Produit la version écoutée : original (ou version nettoyée) avec les passages baissés."""
        from ..nettoyage.analyse import cle, dossier_cache
        from ..nettoyage.manuel import appliquer_zones, normaliser_zones
        from .nettoyage import Tache, _supprimer

        p = self.project
        zones = [list(z) for z in normaliser_zones(zones)]
        base = (p.cleaning or {}).get("base") or ""
        if base and not os.path.exists(base):
            base = ""
        source = base or p.audio_path
        old = (p.cleaning or {}).get("fichier")
        if not zones:
            target = base or None
        else:
            target = str(dossier_cache() / f"attenue-{cle(p.audio_path, str(zones))}-{int(time.time() * 1000) % 10**10}.wav")
        self.editor_page.status.setText("Atténuation des passages choisis…")

        def work(progress, cancel):
            if target and target != base:
                appliquer_zones(source, Path(target), zones, progress=progress, cancel=cancel, duree=p.duration)
            return target

        def done(path):
            p.attenuations = zones
            if path:
                p.cleaning = {**(p.cleaning or {}), "version": 1, "fichier": path, "base": base}
            else:
                p.cleaning = {}
            self.player.wave.set_zones(zones)
            self._mark_dirty()
            if self.project_path:
                self.save()
            if path:
                if self.player.enhance.isChecked():
                    self.player.load(path, keep_position=True)
                else:
                    self.player.enhance.setChecked(True)
            else:
                self._cleaning_reverted()
            if old and old not in (path, base):
                QTimer.singleShot(1500, lambda: _supprimer(old))
            self.editor_page.refresh_header()

        def failed(msg):
            self.editor_page.refresh_header()
            QMessageBox.warning(self, "Atténuer un passage", msg)

        task = Tache(work, self)
        task.progress.connect(lambda t_, v: self.editor_page.status.setText(f"{t_} {int(v * 100)} %"))
        task.done.connect(done)
        task.failed.connect(failed)
        self._start(task)

    def _cleaning_applied(self, cleaning: dict):
        self.project.cleaning = cleaning
        self._mark_dirty()
        if self.project_path:
            self.save()
        if self.player.enhance.isChecked():
            self.player.load(cleaning["fichier"], keep_position=True)
        else:
            self.player.enhance.setChecked(True)  # charge la version nettoyée (toggle_enhance)
        self.editor_page.refresh_header()

    def _cleaning_reverted(self):
        self.project.cleaning = {}
        self.project.attenuations = []
        self.player.wave.set_zones([])
        self._mark_dirty()
        if self.project_path:
            self.save()
        self.player.enhance.blockSignals(True)
        self.player.enhance.setChecked(False)
        self.player.enhance.blockSignals(False)
        self.player.load(self.project.audio_path, keep_position=True)
        self.editor_page.refresh_header()

    def open_modules(self):
        from .nettoyage import ModulesDialog

        ModulesDialog(self).exec()

    def export_audio(self, which: str):
        import shutil

        p = self.project
        if not p:
            return
        if which == "nettoye":
            src = self.cleaned_path()
            if not src:
                QMessageBox.information(self, APP_NAME, "Il n'y a pas encore de version nettoyée : lance d'abord le nettoyage audio.")
                return
            base = Path(self.project_path or p.audio_path).with_suffix("")
            path = self._ask_path("Exporter l'audio nettoyé", f"{base} (nettoyé).wav", ".wav", "Audio WAV")
        else:
            src = p.audio_path
            if not (src and os.path.exists(src)):
                QMessageBox.warning(self, APP_NAME, "L'enregistrement original est introuvable.")
                return
            suffix = Path(src).suffix or ".wav"
            base = Path(self.project_path or src).with_suffix("")
            path = self._ask_path("Exporter l'audio original", f"{base} (original){suffix}", suffix, "Audio")
        if path:
            if os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(src)):
                QMessageBox.warning(self, APP_NAME, "Choisis un autre nom : l'original ne doit pas être écrasé.")
                return
            self._write(lambda: shutil.copyfile(src, path), path)

    def assign_person(self):
        if not self.project:
            return
        menu = QMenu(self)
        current = self.library.person_of(self.project_path) if self.project_path else None
        for person in sorted(self.library.persons, key=lambda p: p.name.lower()):
            a = menu.addAction(person.name)
            a.setCheckable(True)
            a.setChecked(current is not None and current.id == person.id)
            a.triggered.connect(lambda _=False, pid=person.id: self._assign(pid))
        menu.addSeparator()
        menu.addAction("+ Nouvelle personne…", self._assign_new)
        btn = self.editor_page.person_btn
        menu.exec(btn.mapToGlobal(btn.rect().bottomLeft()))

    def _assign_new(self):
        name, ok = QInputDialog.getText(self, "Nouvelle personne", "Nom de la personne interrogée :")
        if ok and name.strip():
            self._assign(self.library.add_person(name.strip()).id)

    def _assign(self, person_id: str):
        if not self.project_path and not self.save_as():
            return
        self.project.person = person_id
        self.library.add_session(person_id, self.project_path)
        self._mark_dirty()
        self.save()
        self.set_project(self.project, self.project_path)

    def save(self) -> bool:
        if not self.project:
            return False
        if not self.project_path:
            return self.save_as()
        try:
            self.project.save(self.project_path)
        except OSError as exc:
            QMessageBox.warning(self, "Enregistrement impossible", str(exc))
            return False
        self.dirty = False
        self._update_title()
        self.editor_page.refresh_header()
        return True

    def save_as(self) -> bool:
        if not self.project:
            return False
        suggestion = self.project_path or default_project_path(self.project.audio_path or str(Path.home() / "transcription"))
        path, _ = QFileDialog.getSaveFileName(self, "Enregistrer la transcription", suggestion, PROJECT_FILTER)
        if not path:
            return False
        if not path.endswith(PROJECT_SUFFIX):
            path += PROJECT_SUFFIX
        self.project_path = path
        self._remember(path)
        return self.save()

    def _autosave(self):
        if self.project and self.dirty and self.project_path:
            self.save()

    # ---------------------------------------------------------------- exports
    def _ask_path(self, title: str, base: str, suffix: str, kind_label: str) -> str | None:
        path, _ = QFileDialog.getSaveFileName(self, title, base, f"{kind_label} (*{suffix})")
        if not path:
            return None
        return path if path.lower().endswith(suffix) else path + suffix

    def export(self, suffix: str):
        if not self.project:
            return
        lab, func = EXPORTERS[suffix]
        options = ExportOptionsDialog(suffix, self)
        if options.exec() != ExportOptionsDialog.Accepted:
            return
        base = str(Path(self.project_path or self.project.audio_path or "transcription").with_suffix(suffix))
        path = self._ask_path(f"Exporter — {lab}", base, suffix, lab)
        if path:
            self._write(lambda: func(self.project, path, **options.options(suffix)), path)

    def export_book_current(self, kind: str):
        if not self.project:
            return
        from ..book import Session

        self._export_book([Session(self.project_path or "", self.project)], self.project.display_title(), kind,
                          Path(self.project_path or self.project.audio_path or "transcription").parent)

    def export_book_person(self, person_id: str, kind: str):
        from ..book import Session

        person = self.library.get(person_id)
        if not person:
            return
        if self.project and self.dirty and self.project_path:
            self.save()
        sessions = [Session(path, project) for path, project in self.library.load_sessions(person)]
        if not sessions:
            QMessageBox.information(self, APP_NAME, "Cette personne n'a pas encore de séance.")
            return
        self._export_book(sessions, person.name, kind, Path(sessions[0].path).parent)

    def _export_book(self, sessions, title: str, kind: str, folder: Path):
        from ..book import export_manuscript, export_quotes, export_themes

        dialog = BookExportDialog(kind, sessions, self.library.themes, self)
        if dialog.exec() != BookExportDialog.Accepted:
            return
        opts = dialog.options()
        names = {"manuscript": "manuscrit", "themes": "passages par thème", "quotes": "citations"}
        path = self._ask_path("Exporter pour le livre", str(folder / f"{title} — {names[kind]}.docx"), ".docx", "Document Word")
        if not path:
            return
        if kind == "manuscript":
            if not opts["narrators"]:
                QMessageBox.information(self, APP_NAME, "Coche au moins une personne dont les paroles sont à garder.")
                return
            self._write(lambda: export_manuscript(sessions, path, title, opts["narrators"], opts["questions"], opts["clean"]), path)
        elif kind == "themes":
            self._write(lambda: export_themes(sessions, path, title, opts.get("themes"), opts["clean"]), path)
        else:
            self._write(lambda: export_quotes(sessions, path, title, opts["clean"]), path)

    def _write(self, fn, path: str):
        try:
            fn()
        except PermissionError:
            QMessageBox.warning(self, "Export impossible", "Le fichier est peut-être ouvert dans un autre logiciel (Word ?). Ferme-le puis réessaie.")
            return
        except Exception as exc:
            QMessageBox.warning(self, "Export impossible", str(exc))
            return
        answer = QMessageBox.question(self, "Export terminé", f"{Path(path).name} est prêt.\nL'ouvrir maintenant ?")
        if answer == QMessageBox.Yes:
            open_file(path)

    def _confirm_discard(self) -> bool:
        if not (self.project and self.dirty):
            return True
        if self.project_path:
            return self.save()
        answer = QMessageBox.question(
            self, APP_NAME, "Enregistrer les modifications de la transcription en cours ?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save,
        )
        if answer == QMessageBox.Save:
            return self.save()
        return answer == QMessageBox.Discard

    def closeEvent(self, event):
        if self._confirm_discard():
            self.player.pause()
            event.accept()
        else:
            event.ignore()

    def forget(self, path: str, ask: bool = True) -> None:
        """Retire une séance du logiciel (liste des récentes, fiche de la personne, recherche).
        Aucun fichier n'est supprimé de l'ordinateur."""
        if ask:
            answer = QMessageBox.question(
                self, "Retirer du logiciel",
                f"Retirer « {Path(path).stem} » du logiciel ?\n\nLe fichier reste sur l'ordinateur, à son "
                f"emplacement :\n{path}\n\nTu pourras le rouvrir plus tard avec « Ouvrir une transcription ».")
            if answer != QMessageBox.Yes:
                return
        key = os.path.normcase(os.path.abspath(path))
        if self.project_path and os.path.normcase(os.path.abspath(self.project_path)) == key:
            if self.dirty:
                self.save()
            self.player.pause()
            self.project, self.project_path, self.dirty = None, None, False
            self.go_home()
        items = self.settings.value("recent", []) or []
        if isinstance(items, str):
            items = [items]
        items = [p for p in items if os.path.normcase(os.path.abspath(p)) != key]
        self.settings.setValue("recent", items)
        self.library.remove_session(path)
        self.home.refresh()
        if self.person_page.person:
            self.person_page.refresh_sessions()
        self._update_actions()
        self._update_title()

    def _recent(self) -> list[str]:
        items = self.settings.value("recent", []) or []
        if isinstance(items, str):
            items = [items]
        return [p for p in items if os.path.exists(p)][:12]

    def _remember(self, path: str):
        items = [path] + [p for p in self._recent() if p != path]
        self.settings.setValue("recent", items[:12])

    # ---------------------------------------------------------------- édition
    def edit_speakers(self):
        if not self.project:
            return
        before = self.editor.history._etat()
        if SpeakersDialog(self.project, self).exec() == SpeakersDialog.Accepted:
            self.editor.history.photo("intervenants renommés ou regroupés", before)
            self._update_undo()
            self.editor.refresh_speakers()
            self.editor_page.refresh_sidebar()
            self._mark_dirty()

    def rediarize(self):
        if not self.project:
            return
        if not (self.project.audio_path and os.path.exists(self.project.audio_path)):
            QMessageBox.warning(self, APP_NAME, "L'enregistrement audio est introuvable : impossible de recalculer les intervenants.")
            return
        dialog = SpeakerCountDialog(self)
        if dialog.exec() != SpeakerCountDialog.Accepted:
            return
        settings = engine.Settings(language=self.project.language, num_speakers=dialog.count.currentData())
        progress = ProgressDialog(engine.Job(self.project.audio_path, settings, project=self.project), self,
                                  "Séparation des intervenants")
        progress.exec()
        if progress.project is None:
            if progress.error:
                QMessageBox.warning(self, "Séparation impossible", progress.error)
            return
        new = progress.project
        new.title, new.person, new.date = self.project.title, self.project.person, self.project.date
        new.cleaning, new.attenuations = self.project.cleaning, self.project.attenuations
        before = self.editor.history._etat()
        self.set_project(new, self.project_path)
        self.editor.history.photo("nouvelle séparation des intervenants", before)
        self._update_undo()
        self._mark_dirty()
        self.save()

    def find_replace(self):
        if not self.project:
            return
        if not hasattr(self, "_find_dialog"):
            self._find_dialog = FindReplaceDialog(self.editor, self)
        self._find_dialog.show()
        self._find_dialog.raise_()
        self._find_dialog.find.setFocus()

    def _split(self):
        i = self.editor.current_index()
        if i >= 0:
            self.editor.cards[i].split_here()

    def _merge(self):
        i = self.editor.current_index()
        if i >= 0:
            self.editor.merge_with_next(i)

    def open_log(self):
        path = engine.log_path()
        if not path.exists():
            path.write_text("", encoding="utf-8")
        open_file(str(path))

    def show_shortcuts(self):
        from .raccourcis import RaccourcisDialog

        RaccourcisDialog(self, {sid: self.raccourci(sid) for sid in self.RACCOURCIS_DEFAUT}).exec()

    def show_about(self):
        QMessageBox.about(self, f"À propos de {APP_NAME}", (
            f"<b>{APP_NAME} {__version__}</b><br>Transcription d'entretiens entièrement sur l'ordinateur.<br><br>"
            "Briques libres utilisées : Whisper (OpenAI, MIT) via faster-whisper et CTranslate2 (MIT), "
            "sherpa-onnx (Apache 2.0) avec la segmentation pyannote 3.0 (MIT), "
            "empreintes vocales WeSpeaker ResNet34 (CC BY 4.0), "
            "Qt for Python / PySide6 (LGPL v3), python-docx (MIT), polices Inter, Space Grotesk et JetBrains Mono (SIL OFL).<br>"
            "Nettoyage audio (modules facultatifs, téléchargés depuis le logiciel) : DeepFilterNet3 (MIT / Apache 2.0), "
            "DPDFNet (Apache 2.0), CED (Apache 2.0), Silero VAD (MIT).<br><br>"
            f"Données et modèles : {engine.data_dir()}"
        ))


def open_file(path: str) -> None:
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606
    else:
        import subprocess

        subprocess.Popen(["xdg-open", path])


def run_app(argv: list[str]) -> int:
    QApplication.setApplicationName(APP_NAME)
    QApplication.setOrganizationName(APP_NAME)
    app = QApplication(argv)
    theme.load_fonts()
    app.setStyleSheet(theme.stylesheet())
    icon_path = Path(__file__).resolve().parent.parent / "resources" / "icon.png"
    if icon_path.exists():
        from PySide6.QtGui import QIcon

        app.setWindowIcon(QIcon(str(icon_path)))
    window = MainWindow()
    window.show()
    for arg in argv[1:]:
        if arg.endswith(PROJECT_SUFFIX) and os.path.exists(arg):
            window.open_project(arg)
        elif os.path.isfile(arg):
            QTimer.singleShot(0, lambda a=arg: window.transcribe_file(a))
    return app.exec()
