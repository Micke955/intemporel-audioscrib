"""Pages : accueil (dépôt, personnes, recherche) et fiche d'une personne (séances, livre)."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QSize, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QMessageBox,
    QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
    QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from ..library import Library, Person
from ..model import SPEAKER_COLORS, Project, format_time
from . import theme
from .widgets import Avatar, Card, DropZone, button, icon, label


def person_color(index: int) -> str:
    return SPEAKER_COLORS[index % len(SPEAKER_COLORS)]


def scroll(widget: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    area.setWidget(widget)
    widget.setObjectName("page")
    area.setObjectName("plainScroll")
    return area


def clear(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout():
            clear(item.layout())


def search_field(placeholder: str) -> QLineEdit:
    field = QLineEdit()
    field.setObjectName("search")
    field.setPlaceholderText(placeholder)
    field.setClearButtonEnabled(True)
    field.addAction(icon("search", theme.FAINT, 16), QLineEdit.LeadingPosition)
    field.setMinimumHeight(42)
    return field


class HomePage(QWidget):
    transcribe_files = Signal(list)
    browse_audio = Signal()
    open_project_dialog = Signal()
    open_queue = Signal()
    open_person = Signal(str)
    open_project = Signal(str)
    open_hit = Signal(object)
    new_person = Signal()
    forget = Signal(str)   # retirer du logiciel (le fichier reste sur l'ordinateur)

    def __init__(self, library: Library, recent=lambda: []):
        super().__init__()
        self.setObjectName("page")
        self.library = library
        self.recent = recent

        # ----- colonne gauche : accroche + dépôt -----
        left = QVBoxLayout()
        left.setSpacing(16)
        left.addWidget(label("TRANSCRIPTION D'ENTRETIENS", "kicker"))
        h1 = QLabel(f'Chaque mot, chaque voix,<br><span style="color:{theme.AMBER}">au bon endroit.</span>')
        h1.setObjectName("h1")
        h1.setTextFormat(Qt.RichText)
        left.addWidget(h1)
        left.addWidget(label("Dépose un enregistrement : il est transcrit sur cet ordinateur, les voix sont "
                             "reconnues, et tu corriges en réécoutant chaque phrase.", "lead", True))
        self.drop = DropZone()
        self.drop.files_dropped.connect(self.transcribe_files)
        self.drop.browse.connect(self.browse_audio)
        left.addWidget(self.drop, 1)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        open_btn = button("Ouvrir une transcription…", icon_name="folder")
        open_btn.clicked.connect(self.open_project_dialog)
        queue_btn = button("File d'attente de nuit…", icon_name="queue")
        queue_btn.clicked.connect(self.open_queue)
        actions.addWidget(open_btn)
        actions.addWidget(queue_btn)
        actions.addStretch()
        left.addLayout(actions)

        # ----- colonne droite : personnes / recherche -----
        panel = QFrame()
        panel.setObjectName("panel")
        right = QVBoxLayout(panel)
        right.setContentsMargins(24, 22, 24, 22)
        right.setSpacing(14)
        head = QHBoxLayout()
        head.addWidget(label("Personnes interrogées", "h2"))
        head.addStretch()
        add = button("Nouvelle personne", icon_name="plus", kind="ghost")
        add.clicked.connect(self.new_person)
        head.addWidget(add)
        right.addLayout(head)
        self.search = search_field("Rechercher dans tous les entretiens (un nom, un lieu…)")
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(350)
        self.search_timer.timeout.connect(self._run_search)
        self.search.textChanged.connect(lambda: self.search_timer.start())
        right.addWidget(self.search)

        self.stack = QStackedWidget()
        persons_box = QWidget()
        self.persons_col = QVBoxLayout(persons_box)
        self.persons_col.setContentsMargins(0, 0, 0, 0)
        self.persons_col.setSpacing(8)
        results_box = QWidget()
        self.results_col = QVBoxLayout(results_box)
        self.results_col.setContentsMargins(0, 0, 0, 0)
        self.results_col.setSpacing(8)
        self.stack.addWidget(scroll(persons_box))
        self.stack.addWidget(scroll(results_box))
        right.addWidget(self.stack, 1)

        grid = QHBoxLayout(self)
        grid.setContentsMargins(48, 36, 48, 32)
        grid.setSpacing(32)
        grid.addLayout(left, 13)
        grid.addWidget(panel, 10)
        self.refresh()

    def refresh(self) -> None:
        clear(self.persons_col)
        if not self.library.persons:
            empty = label("Crée une fiche pour chaque personne interrogée : ses séances, ses thèmes et "
                          "son manuscrit y seront rassemblés.", "muted", True)
            self.persons_col.addWidget(empty)
        for i, person in enumerate(self.library.persons):
            card = Card(clickable=True)
            row = QHBoxLayout(card)
            row.setContentsMargins(14, 12, 14, 12)
            row.setSpacing(14)
            row.addWidget(Avatar(person.initials(), person_color(i), 44))
            texts = QVBoxLayout()
            texts.setSpacing(2)
            texts.addWidget(label(person.name, "h3"))
            n = len(self.library.existing_sessions(person))
            meta = f"{n} séance{'s' if n > 1 else ''}" + ("  ·  autorisation signée ✓" if person.consent else "")
            texts.addWidget(label(meta, "muted"))
            row.addLayout(texts, 1)
            chevron = QLabel()
            chevron.setPixmap(icon("forward", theme.FAINT, 16).pixmap(16, 16))
            row.addWidget(chevron)
            card.clicked.connect(lambda pid=person.id: self.open_person.emit(pid))
            self.persons_col.addWidget(card)

        loose = [p for p in self.recent() if not self.library.person_of(p)][:6]
        if loose:
            self.persons_col.addSpacing(10)
            self.persons_col.addWidget(label("NON RANGÉES", "section"))
            for path in loose:
                card = Card(clickable=True)
                row = QHBoxLayout(card)
                row.setContentsMargins(14, 10, 14, 10)
                ico = QLabel()
                ico.setPixmap(icon("wave", theme.VIOLET_SOFT, 18).pixmap(18, 18))
                row.addWidget(ico)
                row.addWidget(label(Path(path).stem), 1)
                rm = QPushButton()
                rm.setObjectName("tinyAction")
                rm.setIcon(icon("trash", theme.MUTED, 16))
                rm.setToolTip("Retirer du logiciel (le fichier reste sur l'ordinateur)")
                rm.setFixedSize(30, 30)
                rm.clicked.connect(lambda _=False, p=path: self.forget.emit(p))
                row.addWidget(rm)
                card.clicked.connect(lambda p=path: self.open_project.emit(p))
                self.persons_col.addWidget(card)
        self.persons_col.addStretch()

    def _run_search(self) -> None:
        text = self.search.text().strip()
        if len(text) < 2:
            self.stack.setCurrentIndex(0)
            return
        hits = self.library.search(text, extra_paths=self.recent())
        clear(self.results_col)
        self.results_col.addWidget(label(f"{len(hits)} passage{'s' if len(hits) > 1 else ''} trouvé{'s' if len(hits) > 1 else ''}", "section"))
        for hit in hits[:150]:
            card = Card(clickable=True)
            col = QVBoxLayout(card)
            col.setContentsMargins(14, 10, 14, 10)
            col.setSpacing(4)
            who = (hit.person.name + " · " if hit.person else "") + hit.session
            col.addWidget(label(f"{who}  ·  {format_time(hit.start)}  ·  {hit.speaker}", "muted"))
            col.addWidget(label(hit.snippet, None, True))
            card.clicked.connect(lambda h=hit: self.open_hit.emit(h))
            self.results_col.addWidget(card)
        self.results_col.addStretch()
        self.stack.setCurrentIndex(1)


class PersonPage(QWidget):
    back = Signal()
    open_project = Signal(str)
    transcribe_for = Signal(str)
    attach_existing = Signal(str)
    queue_for = Signal(str)
    export_book = Signal(str, str)  # identifiant, type d'export
    changed = Signal()
    forget = Signal(str)

    def __init__(self, library: Library):
        super().__init__()
        self.setObjectName("page")
        self.library = library
        self.person: Person | None = None

        back = button("Accueil", icon_name="back", kind="flat")
        back.clicked.connect(self.back)
        self.avatar = Avatar("?", theme.VIOLET_SOFT, 64)
        self.name = QLineEdit()
        self.name.setStyleSheet(f"font-family:'{theme.title_family()}'; font-size:22pt; font-weight:700; background:transparent; border:1px solid transparent;")
        self.name.editingFinished.connect(self._save_fields)
        self.birth = QLineEdit()
        self.birth.setPlaceholderText("Naissance (ex. 1950, Lyon)")
        self.birth.editingFinished.connect(self._save_fields)
        self.consent = QCheckBox("Autorisation de publication signée")
        self.consent.toggled.connect(self._save_fields)

        head = QHBoxLayout()
        head.setSpacing(18)
        head.addWidget(self.avatar, 0, Qt.AlignTop)
        info = QVBoxLayout()
        info.setSpacing(8)
        info.addWidget(self.name)
        sub = QHBoxLayout()
        sub.addWidget(self.birth, 1)
        sub.addWidget(self.consent)
        info.addLayout(sub)
        head.addLayout(info, 1)

        # séances
        sessions_panel = QFrame()
        sessions_panel.setObjectName("panel")
        sp = QVBoxLayout(sessions_panel)
        sp.setContentsMargins(24, 22, 24, 22)
        sp.setSpacing(12)
        top = QHBoxLayout()
        top.addWidget(label("Séances d'entretien", "h2"))
        top.addStretch()
        add_rec = button("Transcrire un enregistrement", icon_name="plus", kind="primary")
        add_rec.clicked.connect(lambda: self.person and self.transcribe_for.emit(self.person.id))
        add_queue = button("File de nuit", icon_name="queue")
        add_queue.clicked.connect(lambda: self.person and self.queue_for.emit(self.person.id))
        add_existing = button("Ajouter une transcription", icon_name="folder")
        add_existing.clicked.connect(lambda: self.person and self.attach_existing.emit(self.person.id))
        for b in (add_existing, add_queue, add_rec):
            top.addWidget(b)
        sp.addLayout(top)
        box = QWidget()
        self.sessions_col = QVBoxLayout(box)
        self.sessions_col.setContentsMargins(0, 0, 0, 0)
        self.sessions_col.setSpacing(8)
        sp.addWidget(scroll(box), 1)

        # livre
        book = QFrame()
        book.setObjectName("panel")
        bp = QVBoxLayout(book)
        bp.setContentsMargins(24, 22, 24, 22)
        bp.setSpacing(12)
        bp.addWidget(label("Vers le livre", "h2"))
        bp.addWidget(label("Rassemble toutes les séances de cette personne dans un document Word.", "muted", True))
        for kind, title, desc, ico in (
            ("manuscript", "Manuscrit", "Texte continu, sans horodatage", "book"),
            ("themes", "Passages par thème", "Un chapitre par thème", "tag"),
            ("quotes", "Citations", "Les phrases marquées ★", "doc"),
        ):
            card = Card(clickable=True)
            row = QHBoxLayout(card)
            row.setContentsMargins(14, 12, 14, 12)
            row.setSpacing(12)
            pic = QLabel()
            pic.setPixmap(icon(ico, theme.AMBER, 20).pixmap(20, 20))
            pic.setFixedSize(40, 40)
            pic.setAlignment(Qt.AlignCenter)
            pic.setStyleSheet("background:#111815; border:1px solid #2F4540; border-radius:2px;")
            row.addWidget(pic)
            texts = QVBoxLayout()
            texts.setSpacing(2)
            texts.addWidget(label(title, "h3"))
            texts.addWidget(label(desc, "muted"))
            row.addLayout(texts, 1)
            card.setMinimumHeight(70)
            card.clicked.connect(lambda k=kind: self.person and self.export_book.emit(self.person.id, k))
            bp.addWidget(card)
        bp.addSpacing(6)
        bp.addWidget(label("Notes sur la personne", "section"))
        self.notes = QPlainTextEdit()
        self.notes.setObjectName("field")
        self.notes.setPlaceholderText("Liens de parenté, dates importantes, lieux, à vérifier…")
        self.notes.textChanged.connect(lambda: self._notes_timer.start())
        self._notes_timer = QTimer(self)
        self._notes_timer.setSingleShot(True)
        self._notes_timer.setInterval(800)
        self._notes_timer.timeout.connect(self._save_fields)
        self.notes.setMinimumHeight(70)
        bp.addWidget(self.notes, 1)

        columns = QHBoxLayout()
        columns.setSpacing(24)
        columns.addWidget(sessions_panel, 3)
        columns.addWidget(book, 2)

        page = QVBoxLayout(self)
        page.setContentsMargins(48, 22, 48, 28)
        page.setSpacing(16)
        page.addWidget(back, 0, Qt.AlignLeft)
        page.addLayout(head)
        page.addLayout(columns, 1)

    def set_person(self, person: Person) -> None:
        self.person = person
        index = self.library.persons.index(person) if person in self.library.persons else 0
        self.avatar.set(person.initials(), person_color(index))
        for w, v in ((self.name, person.name), (self.birth, person.birth)):
            w.blockSignals(True)
            w.setText(v)
            w.blockSignals(False)
        self.consent.blockSignals(True)
        self.consent.setChecked(person.consent)
        self.consent.blockSignals(False)
        self.notes.blockSignals(True)
        self.notes.setPlainText(person.notes)
        self.notes.blockSignals(False)
        self.refresh_sessions()

    def _save_fields(self) -> None:
        if not self.person:
            return
        p = self.person
        p.name = self.name.text().strip() or p.name
        p.birth = self.birth.text().strip()
        p.consent = self.consent.isChecked()
        p.notes = self.notes.toPlainText()
        index = self.library.persons.index(p) if p in self.library.persons else 0
        self.avatar.set(p.initials(), person_color(index))
        self.library.save()
        self.changed.emit()

    def refresh_sessions(self) -> None:
        clear(self.sessions_col)
        person = self.person
        if not person:
            return
        sessions = self.library.load_sessions(person)
        if not sessions:
            self.sessions_col.addWidget(label("Aucune séance pour l'instant. Transcris un enregistrement ou "
                                              "ajoute une transcription existante.", "muted", True))
        for n, (path, project) in enumerate(sessions):
            card = Card(clickable=True)
            row = QHBoxLayout(card)
            row.setContentsMargins(16, 12, 12, 12)
            row.setSpacing(12)
            num = label(str(n + 1), "h3")
            num.setFixedWidth(26)
            num.setStyleSheet(f"color:{theme.VIOLET_SOFT};")
            row.addWidget(num)
            texts = QVBoxLayout()
            texts.setSpacing(2)
            texts.addWidget(label(project.display_title(), "h3"))
            tagged = sum(1 for t in project.turns if t.tags)
            stars = sum(1 for t in project.turns if t.star)
            meta = [format_time(project.duration)]
            if project.date:
                meta.insert(0, project.date)
            meta.append(f"{len(project.turns)} répliques")
            if tagged:
                meta.append(f"{tagged} passages thématisés")
            if stars:
                meta.append(f"{stars} ★")
            texts.addWidget(label("  ·  ".join(meta), "muted"))
            row.addLayout(texts, 1)
            for ico, tip, delta in (("up", "Monter", -1), ("down", "Descendre", 1)):
                b = QPushButton()
                b.setObjectName("tinyAction")
                b.setIcon(icon(ico, theme.MUTED, 16))
                b.setToolTip(tip)
                b.setFixedSize(34, 34)
                b.clicked.connect(lambda _=False, p=path, d=delta: self._move(p, d))
                row.addWidget(b)
            rm = QPushButton()
            rm.setObjectName("tinyAction")
            rm.setIcon(icon("trash", theme.MUTED, 16))
            rm.setToolTip("Retirer du logiciel ou de cette personne (le fichier reste sur l'ordinateur)")
            rm.setFixedSize(34, 34)
            rm.clicked.connect(lambda _=False, p=path: self._remove(p))
            row.addWidget(rm)
            card.clicked.connect(lambda p=path: self.open_project.emit(p))
            self.sessions_col.addWidget(card)
        self.sessions_col.addStretch()

    def _move(self, path: str, delta: int) -> None:
        self.library.move_session(self.person.id, path, delta)
        self.refresh_sessions()

    def _remove(self, path: str) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Retirer la séance")
        box.setText(f"Retirer « {Path(path).stem} » ?")
        box.setInformativeText("Le fichier reste sur l'ordinateur, à son emplacement :\n" + str(path) +
                               "\n\nTu pourras le rouvrir plus tard avec « Ouvrir une transcription ».")
        logiciel = box.addButton("Retirer du logiciel", QMessageBox.AcceptRole)
        personne = box.addButton("Retirer de cette personne seulement", QMessageBox.ActionRole)
        box.addButton("Annuler", QMessageBox.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is logiciel:
            self.forget.emit(path)
        elif clicked is personne:
            self.library.remove_session(path)
            self.changed.emit()
        else:
            return
        self.refresh_sessions()
