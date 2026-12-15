"""Éditeur de transcription : une carte par réplique (horodatage, intervenant, texte modifiable)."""
from __future__ import annotations

from PySide6.QtCore import QSize, QTimer, Qt, Signal
from PySide6.QtGui import QAction, QColor, QKeySequence, QSyntaxHighlighter, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QInputDialog, QLabel, QMenu, QPlainTextEdit, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

import time

from ..model import Historique, Project, format_time, mots_douteux
from . import theme
from .widgets import Avatar


def initials(name: str) -> str:
    import re

    m = re.fullmatch(r"Intervenant (\d+)", name)
    if m:
        return m.group(1)
    parts = [p for p in re.split(r"[\s\-]+", name) if p]
    return "".join(p[0] for p in parts[:2]).upper() or "?"

def _heure_marqueur(marker: str, default: float) -> float:
    import re

    m = re.search(r"(\d+):(\d{2}):(\d{2})|(\d+):(\d{2})", marker)
    if not m:
        return default
    if m.group(1):
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
    return int(m.group(4)) * 60 + int(m.group(5))


SPLIT_KEYS = QKeySequence("Ctrl+Return")
MERGE_KEYS = QKeySequence("Ctrl+Shift+Return")


class TurnText(QPlainTextEdit):
    """Zone de texte qui prend la hauteur de son contenu (pas de barre de défilement interne)."""

    split_requested = Signal()
    merge_requested = Signal()
    tail_to_next = Signal()
    head_to_prev = Signal()

    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.setFrameShape(QFrame.NoFrame)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)
        self.setTabChangesFocus(True)
        self.setUndoRedoEnabled(False)  # l'historique de la séance s'en charge
        self._fit()

    def _fit(self, *_):
        lines = max(1, int(self.document().documentLayout().documentSize().height()))
        height = lines * self.fontMetrics().lineSpacing() + 2 * int(self.document().documentMargin()) + 4
        if self.height() != height:
            self.setFixedHeight(height)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self._fit)

    undo_requested = Signal()
    redo_requested = Signal()

    def event(self, e):
        # Ctrl+Z / Ctrl+Y vont à l'historique de toute la séance (pas seulement à cette zone)
        if e.type() == e.Type.ShortcutOverride and (e.matches(QKeySequence.Undo) or e.matches(QKeySequence.Redo)):
            e.accept()
            return True
        return super().event(e)

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Undo):
            self.undo_requested.emit()
            return
        if event.matches(QKeySequence.Redo):
            self.redo_requested.emit()
            return
        if event.modifiers() & Qt.AltModifier and event.key() in (Qt.Key_Down, Qt.Key_Up):
            (self.tail_to_next if event.key() == Qt.Key_Down else self.head_to_prev).emit()
            return
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and event.modifiers() & Qt.ControlModifier:
            if event.modifiers() & Qt.ShiftModifier:
                self.merge_requested.emit()
            else:
                self.split_requested.emit()
            return
        super().keyPressEvent(event)


class Douteux(QSyntaxHighlighter):
    """Souligne en orange les mots que la reconnaissance n'a pas bien entendus."""

    def __init__(self, card: "TurnCard"):
        super().__init__(card.text.document())
        self.card = card
        self.fmt = QTextCharFormat()
        self.fmt.setUnderlineStyle(QTextCharFormat.WaveUnderline)
        self.fmt.setUnderlineColor(QColor("#D9A7A0"))
        self.fmt.setBackground(QColor(255, 159, 67, 38))
        self.faute = QTextCharFormat()
        self.faute.setUnderlineStyle(QTextCharFormat.WaveUnderline)
        self.faute.setUnderlineColor(QColor("#C97A63"))

    def highlightBlock(self, text):
        try:
            turn = self.card.turn
        except (IndexError, RuntimeError):
            return
        editor = self.card.editor
        offset = self.currentBlock().position()
        if editor.spell is not None:
            for a, b in editor.spell.fautes(text, editor.spell_exclude):
                self.setFormat(a, b - a, self.faute)
        if not editor.show_doubtful:
            return
        for a, b, _w in mots_douteux(turn):
            lo, hi = max(a, offset), min(b, offset + len(text))
            if hi > lo:
                self.setFormat(lo - offset, hi - lo, self.fmt)


class TurnCard(QFrame):
    seek_requested = Signal(float)
    edited = Signal()

    def __init__(self, editor: "Editor", index: int):
        super().__init__()
        self.editor = editor
        self.index = index
        self.setObjectName("turnCard")
        self.setProperty("active", False)
        turn = editor.project.turns[index]

        self.avatar = Avatar("?", "#D9A7A0", 38)
        self.speaker_btn = QPushButton()
        self.speaker_btn.setObjectName("flat")
        self.speaker_btn.setCursor(Qt.PointingHandCursor)
        self.speaker_btn.setToolTip("Changer l'intervenant de cette réplique")
        self.speaker_btn.clicked.connect(self._speaker_menu)

        self.time_btn = QPushButton(format_time(turn.start))
        self.time_btn.setObjectName("timeChip")
        self.time_btn.setToolTip("Écouter à partir d'ici")
        self.time_btn.setCursor(Qt.PointingHandCursor)
        self.time_btn.clicked.connect(lambda: self.seek_requested.emit(self.turn.start))

        self.playing = QLabel("● En lecture")
        self.playing.setStyleSheet(f"color:{theme.AMBER}; font-weight:600; font-size:9pt;")
        self.playing.hide()

        self.star_btn = QPushButton("★")
        self.star_btn.setObjectName("star")
        self.star_btn.setCheckable(True)
        self.star_btn.setChecked(turn.star)
        self.star_btn.setCursor(Qt.PointingHandCursor)
        self.star_btn.setToolTip("Citation à garder pour le livre")
        self.star_btn.toggled.connect(self._on_star)

        self.text = TurnText(turn.text)
        self.text.setObjectName("turnText")
        self._last_text = turn.text
        self.highlighter = Douteux(self)
        self.text.textChanged.connect(self._on_text)
        self.text.undo_requested.connect(self.editor.undo)
        self.text.redo_requested.connect(self.editor.redo)
        self.text.split_requested.connect(self.split_here)
        self.text.merge_requested.connect(self.merge_next)
        self.text.tail_to_next.connect(lambda: self.editor.move_tail(self.index, self.text.textCursor().position()))
        self.text.head_to_prev.connect(lambda: self.editor.move_head(self.index, self.text.textCursor().position()))
        self.text.setContextMenuPolicy(Qt.CustomContextMenu)
        self.text.customContextMenuRequested.connect(self._text_menu)

        self.note_label = QLabel()
        self.note_label.setWordWrap(True)
        self.note_label.setStyleSheet(f"color:{theme.AMBER}; font-style:italic; font-size:10pt;")

        self.tags_row = QHBoxLayout()
        self.tags_row.setSpacing(6)
        self.tags_row.setContentsMargins(0, 0, 0, 0)

        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(self.speaker_btn)
        head.addWidget(self.time_btn)
        head.addWidget(self.playing)
        head.addStretch()
        head.addWidget(self.star_btn)

        body = QVBoxLayout()
        body.setSpacing(4)
        body.addLayout(head)
        body.addWidget(self.text)
        body.addWidget(self.note_label)
        body.addLayout(self.tags_row)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(14)
        layout.addWidget(self.avatar, 0, Qt.AlignTop)
        layout.addLayout(body, 1)
        self.refresh_speaker()
        self.refresh_tags()

    @property
    def turn(self):
        return self.editor.project.turns[self.index]

    def refresh_speaker(self) -> None:
        project = self.editor.project
        color = project.speaker_color(self.turn.speaker)
        name = project.speaker_name(self.turn.speaker)
        self.speaker_btn.setText(name)
        self.speaker_btn.setStyleSheet(f"color:{color}; font-weight:700; padding:0; text-align:left;")
        self.avatar.set(initials(name), color)

    def refresh_tags(self) -> None:
        while self.tags_row.count():
            item = self.tags_row.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        for tag in self.turn.tags:
            chip = QPushButton(f"#{tag}  ×")
            chip.setObjectName("tagChip")
            chip.setCursor(Qt.PointingHandCursor)
            chip.setToolTip("Retirer ce thème")
            chip.clicked.connect(lambda _=False, t=tag: self.toggle_tag(t))
            self.tags_row.addWidget(chip)
        add = QPushButton("+ Thème")
        add.setObjectName("tinyAction")
        add.setCursor(Qt.PointingHandCursor)
        add.setToolTip("Ranger ce passage dans un thème (chapitre du livre)")
        add.clicked.connect(lambda: self._tag_menu(add))
        self.tags_row.addWidget(add)
        note = QPushButton("Note" if not self.turn.note else "Modifier la note")
        note.setObjectName("tinyAction")
        note.setCursor(Qt.PointingHandCursor)
        note.clicked.connect(self._edit_note)
        self.tags_row.addWidget(note)
        self.tags_row.addStretch()
        self.note_label.setText(f"Note : {self.turn.note}" if self.turn.note else "")
        self.note_label.setVisible(bool(self.turn.note))

    def toggle_tag(self, tag: str) -> None:
        self.editor.history.photo("thème")
        tags = self.turn.tags
        if tag in tags:
            tags.remove(tag)
        else:
            tags.append(tag)
        self.refresh_tags()
        self.edited.emit()
        self.editor.tags_changed.emit()

    def _tag_menu(self, anchor):
        menu = QMenu(self)
        for theme_name in self.editor.themes():
            a = menu.addAction(theme_name)
            a.setCheckable(True)
            a.setChecked(theme_name in self.turn.tags)
            a.triggered.connect(lambda _=False, t=theme_name: self.toggle_tag(t))
        menu.addSeparator()
        menu.addAction("Nouveau thème…", self._new_tag)
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def _new_tag(self):
        name, ok = QInputDialog.getText(self, "Nouveau thème", "Nom du thème (ex. « La guerre », « Le métier ») :")
        if ok and name.strip():
            self.editor.theme_added.emit(name.strip())
            if name.strip() not in self.turn.tags:
                self.toggle_tag(name.strip())

    def _edit_note(self):
        text, ok = QInputDialog.getMultiLineText(self, "Note", "Note sur ce passage (pour toi, pas dans la transcription) :", self.turn.note)
        if ok and text.strip() != self.turn.note:
            self.editor.history.photo("note")
            self.turn.note = text.strip()
            self.refresh_tags()
            self.edited.emit()

    def _on_star(self, on: bool):
        if self.turn.star != on:
            self.editor.history.photo("citation")
            self.turn.star = on
            self.edited.emit()

    def set_active(self, active: bool) -> None:
        if self.property("active") != active:
            self.setProperty("active", active)
            self.playing.setVisible(active)
            self.style().unpolish(self)
            self.style().polish(self)
            self.text.style().unpolish(self.text)
            self.text.style().polish(self.text)

    def _on_text(self):
        new = self.text.toPlainText()
        if new == self._last_text:
            return
        self.editor.before_typing(self.index, self._last_text)
        self.turn.set_text(new)
        self._last_text = new
        QTimer.singleShot(0, self.highlighter.rehighlight)
        self.edited.emit()

    def _replace_range(self, a: int, b: int, text: str):
        c = self.text.textCursor()
        c.setPosition(a)
        c.setPosition(b, QTextCursor.KeepAnchor)
        c.insertText(text)

    def word_at(self, pos: int):
        for a, b, w in mots_douteux(self.turn):
            if a <= pos <= b:
                return a, b, w
        return None

    def _speaker_menu(self):
        project = self.editor.project
        menu = QMenu(self)
        for sid in project.speaker_ids():
            action = menu.addAction(project.speaker_name(sid))
            action.setCheckable(True)
            action.setChecked(sid == self.turn.speaker)
            action.triggered.connect(lambda _=False, s=sid: self.editor.set_speaker(self.index, s))
        menu.addSeparator()
        menu.addAction("Nouvel intervenant…", self._new_speaker)
        menu.addAction("Renommer les intervenants…", self.editor.rename_requested.emit)
        menu.exec(self.speaker_btn.mapToGlobal(self.speaker_btn.rect().bottomLeft()))

    def _new_speaker(self):
        name, ok = QInputDialog.getText(self, "Nouvel intervenant", "Nom :")
        if ok and name.strip():
            sid = self.editor.project.add_speaker()
            self.editor.project.rename_speaker(sid, name)
            self.editor.set_speaker(self.index, sid)

    def _text_menu(self, pos):
        menu = self.text.createStandardContextMenu()
        menu.addSeparator()
        split = QAction("Couper la réplique ici", menu)
        split.setShortcut(SPLIT_KEYS)
        split.triggered.connect(self.split_here)
        merge = QAction("Fusionner avec la réplique suivante", menu)
        merge.setShortcut(MERGE_KEYS)
        merge.triggered.connect(self.merge_next)
        merge.setEnabled(self.index + 1 < len(self.editor.project.turns))
        delete = QAction("Supprimer la réplique", menu)
        delete.triggered.connect(lambda: self.editor.delete_turn(self.index))
        cur = self.text.textCursor().position()
        here = self.text.cursorForPosition(pos).position()
        hit = self.word_at(here)
        if hit and hit[2] is None:
            hit = None  # marqueur [inaudible] : à compléter à la main
        faute = self.editor.spelling_at(self.text.toPlainText(), here)
        if faute:
            a, b, mot = faute
            first = menu.actions()[0]
            sugg = self.editor.spell.suggestions(mot)
            for sgg in sugg or []:
                act = QAction(sgg, menu)
                f = act.font()
                f.setBold(True)
                act.setFont(f)
                act.triggered.connect(lambda _=False, a=a, b=b, sgg=sgg: self._replace_range(a, b, sgg))
                menu.insertAction(first, act)
            if not sugg:
                none = QAction("(aucune suggestion)", menu)
                none.setEnabled(False)
                menu.insertAction(first, none)
            add = QAction(f"Ajouter « {mot} » au dictionnaire", menu)
            add.triggered.connect(lambda: self.editor.spell_add(mot))
            ign = QAction("Ignorer ce mot", menu)
            ign.triggered.connect(lambda: self.editor.spell_ignore(mot))
            menu.insertAction(first, add)
            menu.insertAction(first, ign)
            menu.insertSeparator(first)
        if hit:
            ok_word = QAction(f"« {hit[2].text.strip()} » est juste (ne plus le signaler)\tF4", menu)
            ok_word.triggered.connect(lambda: self.editor.validate_word(self.index, hit[0]))
            menu.insertAction(menu.actions()[0], ok_word)
            ecoute = QAction("Écouter ce mot", menu)
            ecoute.triggered.connect(lambda: self.editor.listen_requested.emit(hit[2].start - 1.0, hit[2].end + 0.6))
            menu.insertAction(menu.actions()[1], ecoute)
            menu.insertSeparator(menu.actions()[2])
        tail = QAction("Le texte après le curseur va à la réplique suivante\tAlt+↓", menu)
        tail.triggered.connect(lambda: self.editor.move_tail(self.index, cur))
        tail.setEnabled(self.index + 1 < len(self.editor.project.turns))
        head = QAction("Le texte avant le curseur va à la réplique précédente\tAlt+↑", menu)
        head.triggered.connect(lambda: self.editor.move_head(self.index, cur))
        head.setEnabled(self.index > 0)
        for a in (split, merge, tail, head, delete):
            menu.addAction(a)
        menu.exec(self.text.mapToGlobal(pos))

    def split_here(self):
        self.editor.split_turn(self.index, self.text.textCursor().position())

    def merge_next(self):
        self.editor.merge_with_next(self.index)


class Editor(QScrollArea):
    seek_requested = Signal(float)
    listen_requested = Signal(float, float)   # écouter un passage puis s'arrêter
    history_changed = Signal()
    modified = Signal()
    rename_requested = Signal()
    tags_changed = Signal()
    theme_added = Signal(str)
    speakers_visibility_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project = Project()
        self.cards: list[TurnCard] = []
        self.active = -1
        self.follow = True
        self.filter_theme: str | None = None
        self.filter_star = False
        self.hidden_speakers: set[str] = set()  # intervenants masqués dans l'éditeur (rien n'est supprimé)
        self.themes = lambda: []
        self.show_doubtful = True
        self.spell = None              # vérificateur d'orthographe (None : désactivé)
        self.spell_exclude: set[str] = set()
        self.history = Historique(self.project)
        self._typing = (-1, 0.0)  # (réplique, instant de la dernière frappe)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.container = QWidget()
        self.container.setObjectName("editorContainer")
        self.column = QVBoxLayout(self.container)
        self.column.setContentsMargins(40, 24, 40, 28)
        self.column.setSpacing(12)
        self.setWidget(self.container)

    def sizeHint(self):
        return QSize(900, 600)

    # ----- construction -----
    def set_project(self, project: Project) -> None:
        self.project = project
        self.hidden_speakers = set()
        self.history = Historique(project)
        self._typing = (-1, 0.0)
        self.rebuild()
        self.history_changed.emit()

    # ----- annuler / rétablir -----
    def snapshot(self, libelle: str) -> None:
        self.history.photo(libelle)
        self._typing = (-1, 0.0)
        self.history_changed.emit()

    def before_typing(self, index: int, old_text: str) -> None:
        """Les frappes dans une même réplique sont regroupées (une étape d'annulation par
        réplique et par pause de plus de 2 secondes)."""
        if getattr(self, "_bulk", False):
            return
        now = time.monotonic()
        last_index, last_time = self._typing
        if index != last_index or now - last_time > 2.0:
            turns = [t.to_dict() for t in self.project.turns]
            turns[index]["text"] = old_text  # état juste avant cette frappe
            import json

            self.history.photo("correction du texte", json.dumps({"speakers": self.project.speakers, "turns": turns},
                                                                 ensure_ascii=False))
            self.history_changed.emit()
        self._typing = (index, now)

    def _restore(self, fn, before) -> str | None:
        libelle = fn()
        if libelle is None:
            return None
        after = [t.text for t in self.project.turns]
        idx, pos = 0, 0
        for i in range(max(len(before), len(after))):
            a = before[i] if i < len(before) else None
            b = after[i] if i < len(after) else None
            if a != b:
                idx = min(i, len(after) - 1)
                if a is not None and b is not None:
                    pos = next((k for k in range(min(len(a), len(b))) if a[k] != b[k]), min(len(a), len(b)))
                break
        self._typing = (-1, 0.0)
        self.rebuild(focus=max(0, idx), cursor=pos)
        self.modified.emit()
        self.tags_changed.emit()
        self.history_changed.emit()
        return libelle

    def undo(self) -> str | None:
        return self._restore(self.history.annuler, [t.text for t in self.project.turns])

    def redo(self) -> str | None:
        return self._restore(self.history.retablir, [t.text for t in self.project.turns])

    # ----- mots à vérifier -----
    def doubtful_count(self) -> int:
        return sum(len(mots_douteux(t)) for t in self.project.turns)

    def next_doubtful(self, backward: bool = False) -> bool:
        """Sélectionne le mot à vérifier suivant (ou précédent) et le fait écouter."""
        items = [(j, a, b, w) for j, t in enumerate(self.project.turns) for a, b, w in mots_douteux(t)]
        if not items or not self.cards:
            return False
        i = max(self.current_index(), 0)
        card = self.cards[i]
        focused = card.text.hasFocus()
        cur = card.text.textCursor()
        if backward:
            pos = cur.selectionStart()
            cands = [it for it in items if it[0] < i or (it[0] == i and (not focused or it[2] <= pos))]
            pick = cands[-1] if cands else items[-1]
        else:
            pos = cur.selectionEnd()
            cands = [it for it in items if it[0] > i or (it[0] == i and (not focused or it[1] >= pos))]
            pick = cands[0] if cands else items[0]
        j, a, b, w = pick
        self.select(j, a, b)
        if w is not None:
            self.listen_requested.emit(max(0.0, w.start - 1.0), w.end + 0.6)
        else:  # [inaudible h:mm:ss] : on réécoute autour de l'heure notée
            t = _heure_marqueur(self.project.turns[j].text[a:b], self.project.turns[j].start)
            self.listen_requested.emit(max(0.0, t - 2.0), t + 3.0)
        return True

    def select(self, index: int, a: int, b: int) -> None:
        if self.filter_theme or self.filter_star:
            self.set_filter(None, False)
        self.reveal(index)
        card = self.cards[index]
        self.ensureWidgetVisible(card, 0, 140)
        card.text.setFocus()
        c = card.text.textCursor()
        c.setPosition(a)
        c.setPosition(b, QTextCursor.KeepAnchor)
        card.text.setTextCursor(c)

    def validate_word(self, index: int | None = None, pos: int | None = None) -> bool:
        """Le mot douteux sous le curseur est juste : il n'est plus signalé."""
        if index is None:
            index = self.current_index()
            if index < 0:
                return False
            pos = self.cards[index].text.textCursor().selectionStart()
        hit = self.cards[index].word_at(pos)
        if not hit or hit[2] is None:
            return False
        self.snapshot("mot vérifié")
        hit[2].prob = 1.0
        self.cards[index].highlighter.rehighlight()
        self.modified.emit()
        return True

    def validate_and_next(self) -> None:
        self.validate_word()
        self.next_doubtful()

    # ----- orthographe -----
    def set_spellcheck(self, on: bool) -> bool:
        from ..orthographe import instance

        self.spell = instance() if on else None
        self._spell_names()
        for card in self.cards:
            card.highlighter.rehighlight()
        return self.spell is not None

    def _spell_names(self):
        names = set()
        for sid in self.project.speaker_ids():
            names.update(w.lower() for w in self.project.speaker_name(sid).split())
        self.spell_exclude = names

    def spelling_at(self, text: str, pos: int):
        if self.spell is None:
            return None
        for a, b in self.spell.fautes(text, self.spell_exclude):
            if a <= pos <= b:
                return a, b, text[a:b]
        return None

    def spell_add(self, mot: str):
        self.spell.ajouter(mot)
        for card in self.cards:
            card.highlighter.rehighlight()

    def spell_ignore(self, mot: str):
        self.spell.ignorer(mot)
        for card in self.cards:
            card.highlighter.rehighlight()

    def set_show_doubtful(self, on: bool) -> None:
        self.show_doubtful = on
        for card in self.cards:
            card.highlighter.rehighlight()

    def rebuild(self, focus: int | None = None, cursor: int = 0) -> None:
        self.setUpdatesEnabled(False)
        while self.column.count():
            item = self.column.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        self.cards = []
        for i in range(len(self.project.turns)):
            card = TurnCard(self, i)
            card.seek_requested.connect(self.seek_requested)
            card.edited.connect(self.modified)
            self.cards.append(card)
            self.column.addWidget(card)
        self.column.addStretch()
        self.active = -1
        self.apply_filter()
        self.setUpdatesEnabled(True)
        if focus is not None and 0 <= focus < len(self.cards):
            QTimer.singleShot(0, lambda: self._focus(focus, cursor))

    def _focus(self, index: int, cursor: int) -> None:
        card = self.cards[index]
        self.ensureWidgetVisible(card, 0, 80)
        card.text.setFocus()
        c = card.text.textCursor()
        c.setPosition(min(cursor, len(card.text.toPlainText())))
        card.text.setTextCursor(c)

    def set_filter(self, theme_name: str | None = None, star: bool = False) -> None:
        self.filter_theme, self.filter_star = theme_name, star
        self.apply_filter()

    def apply_filter(self) -> None:
        for card in self.cards:
            t = card.turn
            visible = ((self.filter_theme is None or self.filter_theme in t.tags) and (not self.filter_star or t.star)
                       and t.speaker not in self.hidden_speakers)
            card.setVisible(visible)

    def set_speaker_hidden(self, sid: str, hidden: bool) -> None:
        """Masque ou réaffiche les répliques d'un intervenant (affichage seulement)."""
        if hidden:
            self.hidden_speakers.add(sid)
        else:
            self.hidden_speakers.discard(sid)
        self.apply_filter()
        self.speakers_visibility_changed.emit()

    def reveal(self, index: int) -> None:
        """Réaffiche l'intervenant d'une réplique qu'on veut atteindre (recherche, mot à vérifier…)."""
        if 0 <= index < len(self.project.turns) and self.project.turns[index].speaker in self.hidden_speakers:
            self.set_speaker_hidden(self.project.turns[index].speaker, False)

    def focus_turn(self, index: int) -> None:
        if 0 <= index < len(self.cards):
            self.set_filter(None, False)
            self.reveal(index)
            QTimer.singleShot(50, lambda: self._focus(index, 0))

    def refresh_speakers(self) -> None:
        self._spell_names()
        for card in self.cards:
            card.refresh_speaker()

    # ----- lecture -----
    def set_time(self, seconds: float) -> None:
        index = self.project.turn_at(seconds)
        if index == self.active:
            return
        if 0 <= self.active < len(self.cards):
            self.cards[self.active].set_active(False)
        self.active = index
        if 0 <= index < len(self.cards):
            card = self.cards[index]
            card.set_active(True)
            if self.follow and not card.text.hasFocus():
                self.ensureWidgetVisible(card, 0, 120)

    def current_index(self) -> int:
        focus = self.focusWidget() if hasattr(self, "focusWidget") else None
        for i, card in enumerate(self.cards):
            if card.text.hasFocus():
                return i
        return self.active

    # ----- modifications -----
    def set_speaker(self, index: int, speaker_id: str) -> None:
        if self.project.turns[index].speaker == speaker_id:
            return
        self.snapshot("changement d'intervenant")
        self.project.turns[index].speaker = speaker_id
        self.cards[index].refresh_speaker()
        self.modified.emit()

    def split_turn(self, index: int, char_pos: int) -> None:
        self.snapshot("coupe de la réplique")
        new_index = self.project.split_turn(index, char_pos)
        if new_index != index:
            self.rebuild(focus=new_index, cursor=0)
            self.modified.emit()

    def merge_with_next(self, index: int) -> None:
        if index + 1 >= len(self.project.turns):
            return
        cursor = len(self.project.turns[index].text)
        self.snapshot("fusion des répliques")
        self.project.merge_with_next(index)
        self.rebuild(focus=index, cursor=cursor)
        self.modified.emit()

    def move_tail(self, index: int, char_pos: int) -> None:
        self.snapshot("texte déplacé")
        target = self.project.move_tail_to_next(index, char_pos)
        if target != index or char_pos == 0:
            self.rebuild(focus=target, cursor=0)
            self.modified.emit()

    def move_head(self, index: int, char_pos: int) -> None:
        self.snapshot("texte déplacé")
        before = len(self.project.turns)
        target = self.project.move_head_to_prev(index, char_pos)
        if len(self.project.turns) != before or target != index:
            self.rebuild(focus=target, cursor=len(self.project.turns[target].text))
            self.modified.emit()

    def delete_turn(self, index: int) -> None:
        self.snapshot("réplique supprimée")
        self.project.delete_turn(index)
        self.rebuild(focus=min(index, len(self.project.turns) - 1))
        self.modified.emit()

    def replace_all(self, find: str, replace: str, case_sensitive: bool = False) -> int:
        import re

        if not find:
            return 0
        pattern = re.compile(re.escape(find), 0 if case_sensitive else re.IGNORECASE)
        if any(pattern.search(t.text) for t in self.project.turns):
            self.snapshot("remplacement")
        count = 0
        self._bulk = True
        try:
            for card in self.cards:
                new, n = pattern.subn(replace, card.turn.text)
                if n:
                    count += n
                    card.text.setPlainText(new)  # met aussi à jour la réplique
        finally:
            self._bulk = False
        return count

    def find_next(self, text: str, case_sensitive: bool = False) -> bool:
        if not text:
            return False
        start = max(self.current_index(), 0)
        order = list(range(start, len(self.cards))) + list(range(0, start))
        for i in order:
            card = self.cards[i]
            haystack = card.text.toPlainText()
            pos_from = card.text.textCursor().selectionEnd() if i == start and card.text.hasFocus() else 0
            pos = (haystack if case_sensitive else haystack.lower()).find(text if case_sensitive else text.lower(), pos_from)
            if pos >= 0:
                self.ensureWidgetVisible(card, 0, 80)
                card.text.setFocus()
                c = card.text.textCursor()
                c.setPosition(pos)
                c.setPosition(pos + len(text), QTextCursor.KeepAnchor)
                card.text.setTextCursor(c)
                return True
        return False
