"""Fenêtres : réglages de transcription, progression, intervenants, rechercher/remplacer, export."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QProgressBar, QPushButton, QSlider, QSpinBox,
    QTableWidget, QTableWidgetItem, QHeaderView, QVBoxLayout, QWidget,
)

from .. import engine
from ..model import Project
from . import theme
from .widgets import Segmented, button, icon, label


NEW_PERSON = "__nouvelle__"


def _dialog_frame(dialog: QDialog, title: str, subtitle: str = "", icon_name: str = "wave") -> QVBoxLayout:
    """En-tête commun des fenêtres : pastille d'icône, titre, sous-titre."""
    dialog.setWindowTitle(title)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(28, 24, 28, 22)
    layout.setSpacing(16)
    head = QHBoxLayout()
    head.setSpacing(14)
    ico = QLabel()
    ico.setPixmap(icon(icon_name, theme.VIOLET_SOFT, 22).pixmap(22, 22))
    ico.setFixedSize(48, 48)
    ico.setAlignment(Qt.AlignCenter)
    ico.setStyleSheet("background:#131C19; border:1px solid #2F4540; border-radius:2px;")
    texts = QVBoxLayout()
    texts.setSpacing(2)
    texts.addWidget(label(title, "h2"))
    if subtitle:
        sub = label(subtitle, "muted", True)
        texts.addWidget(sub)
    head.addWidget(ico, 0, Qt.AlignTop)
    head.addLayout(texts, 1)
    layout.addLayout(head)
    return layout


def _field(title: str, widget, hint: str = "") -> QVBoxLayout:
    box = QVBoxLayout()
    box.setSpacing(6)
    lab = label(title)
    lab.setStyleSheet(f"color:{theme.MUTED}; font-weight:600; font-size:9.5pt;")
    box.addWidget(lab)
    if isinstance(widget, QWidget):
        box.addWidget(widget)
    else:
        box.addLayout(widget)
    if hint:
        box.addWidget(label(hint, "muted", True))
    return box


def _notice(text: str) -> QFrame:
    frame = QFrame()
    frame.setObjectName("notice")
    row = QHBoxLayout(frame)
    row.setContentsMargins(14, 10, 14, 10)
    row.setSpacing(10)
    ico = QLabel()
    ico.setPixmap(icon("shield", theme.AMBER, 16).pixmap(16, 16))
    row.addWidget(ico, 0, Qt.AlignTop)
    row.addWidget(label(text, None, True), 1)
    return frame


def _buttons(ok_text: str, cancel_text: str = "Annuler", ok_icon: str | None = None):
    row = QHBoxLayout()
    row.addStretch()
    cancel = button(cancel_text)
    ok = button(ok_text, icon_name=ok_icon, kind="primary")
    ok.setDefault(True)
    row.addWidget(cancel)
    row.addWidget(ok)
    return row, ok, cancel


SPEAKER_CHOICES = [("Auto", 0), ("1", 1), ("2", 2), ("3", 3), ("4", 4), ("5", 5), ("6", 6)]


def person_combo(library, current: str | None = None, allow_none: bool = True) -> QComboBox:
    combo = QComboBox()
    if allow_none:
        combo.addItem("Ne pas ranger pour l'instant", "")
    for p in sorted(library.persons, key=lambda p: p.name.lower()):
        combo.addItem(p.name, p.id)
    combo.addItem("+ Nouvelle personne…", NEW_PERSON)
    if current:
        combo.setCurrentIndex(max(0, combo.findData(current)))
    return combo


def resolve_person(combo: QComboBox, library, parent) -> str | None:
    """Renvoie l'identifiant choisi (crée la personne si besoin) ; None si annulé."""
    from PySide6.QtWidgets import QInputDialog

    value = combo.currentData()
    if value != NEW_PERSON:
        return value or ""
    name, ok = QInputDialog.getText(parent, "Nouvelle personne", "Nom de la personne interrogée :")
    if not ok or not name.strip():
        return None
    return library.add_person(name.strip()).id


class TranscribeDialog(QDialog):
    """Réglages avant de lancer la transcription d'un enregistrement."""

    def __init__(self, audio_path: str, parent=None, settings: engine.Settings | None = None,
                 library=None, person_id: str | None = None):
        super().__init__(parent)
        self.library = library
        settings = settings or engine.Settings()
        layout = _dialog_frame(self, "Nouvelle transcription", Path(audio_path).name)
        self.setMinimumWidth(640)

        self.speakers = Segmented(SPEAKER_CHOICES, settings.num_speakers if settings.num_speakers else 2)
        layout.addLayout(_field("Combien de personnes parlent ?", self.speakers,
                                "Pour un entretien, indiquer le nombre exact donne le meilleur résultat."))

        self.quality = Segmented([(f"{label_}\n{hint}", key) for key, (label_, hint) in {
            "rapide": ("Rapide", "brouillon express"),
            "equilibre": ("Équilibrée", "bon compromis"),
            "precis": ("Précise", "recommandée"),
        }.items()], settings.quality, card=True)
        layout.addLayout(_field("Qualité", self.quality))

        row = QHBoxLayout()
        row.setSpacing(12)
        self.language = QComboBox()
        for code, name in engine.LANGUAGES.items():
            self.language.addItem(name, code)
        self.language.setCurrentIndex(max(0, self.language.findData(settings.language)))
        row.addLayout(_field("Langue parlée", self.language), 1)
        self.person = person_combo(library, person_id) if library is not None else None
        if self.person is not None:
            row.addLayout(_field("Personne interrogée", self.person), 1)
        layout.addLayout(row)

        row2 = QHBoxLayout()
        row2.setSpacing(12)
        self.title = QLineEdit()
        self.title.setPlaceholderText("ex. Séance 2 — l'école")
        self.date = QLineEdit()
        self.date.setPlaceholderText("AAAA-MM-JJ")
        from datetime import date

        self.date.setText(date.today().isoformat())
        row2.addLayout(_field("Titre de la séance", self.title), 2)
        row2.addLayout(_field("Date de l'entretien", self.date), 1)
        layout.addLayout(row2)

        layout.addWidget(_notice("Tout se fait sur cet ordinateur. Au premier usage, les modèles d'IA sont "
                                 "téléchargés une seule fois (environ 1,7 Go)."))
        buttons, ok, cancel = _buttons("Transcrire", ok_icon="wave")
        ok.clicked.connect(self._accept)
        cancel.clicked.connect(self.reject)
        layout.addLayout(buttons)
        self.person_id = ""

    def _accept(self):
        if self.person is not None:
            pid = resolve_person(self.person, self.library, self)
            if pid is None:
                return
            self.person_id = pid
        self.accept()

    def settings(self) -> engine.Settings:
        return engine.Settings(language=self.language.currentData(), quality=self.quality.value(),
                               num_speakers=self.speakers.value())


class SpeakerCountDialog(QDialog):
    """Refaire la séparation des intervenants (sans retranscrire)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Refaire la séparation des intervenants")
        self.count = QComboBox()
        self.count.addItem("Automatique", 0)
        for n in range(2, 9):
            self.count.addItem(str(n), n)
        self.count.setCurrentIndex(1)
        info = QLabel(
            "Le texte et tes corrections sont conservés ; seuls les intervenants sont recalculés. "
            "Indiquer le nombre exact de personnes donne le meilleur résultat. "
            "Les noms donnés aux intervenants seront à refaire."
        )
        info.setWordWrap(True)
        info.setObjectName("hint")
        form = QFormLayout()
        form.addRow("Nombre de personnes", self.count)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Recalculer")
        buttons.button(QDialogButtonBox.Cancel).setText("Annuler")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(info)
        layout.addWidget(buttons)
        self.setMinimumWidth(440)


class Worker(QThread):
    progress = Signal(str, float)
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, job: engine.Job, parent=None):
        super().__init__(parent)
        self.job = job

    def run(self):
        try:
            project = engine.run(self.job, lambda text, value: self.progress.emit(text, value))
        except engine.Cancelled:
            self.failed.emit("")
        except Exception as exc:  # affiché à l'utilisateur
            self.failed.emit(str(exc) or exc.__class__.__name__)
        else:
            self.finished_ok.emit(project)


class ProgressDialog(QDialog):
    def __init__(self, job: engine.Job, parent=None, title: str = "Transcription en cours"):
        super().__init__(parent)
        self.setWindowFlag(Qt.WindowCloseButtonHint, False)
        self.setMinimumWidth(620)
        self.job = job
        self.project: Project | None = None
        self.error: str | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 22)
        layout.setSpacing(16)
        self.setWindowTitle(title)
        head = QHBoxLayout()
        head.addWidget(label(title, "h2"))
        head.addStretch()
        self.percent = label("0 %", "bigNumber")
        head.addWidget(self.percent)
        layout.addLayout(head)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setFixedHeight(10)
        layout.addWidget(self.bar)
        self.label = label("Démarrage…", "lead", True)
        layout.addWidget(self.label)
        row = QHBoxLayout()
        row.addWidget(label("Tu peux continuer à utiliser l'ordinateur pendant ce temps.", "muted"), 1)
        self.cancel_btn = button("Annuler")
        self.cancel_btn.clicked.connect(self._cancel)
        row.addWidget(self.cancel_btn)
        layout.addLayout(row)

        self.worker = Worker(job, self)
        self.worker.progress.connect(self._on_progress)
        self.worker.finished_ok.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def _on_progress(self, text: str, value: float):
        self.label.setText(text)
        if value < 0:
            self.bar.setRange(0, 0)
        else:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(value * 1000))
            self.percent.setText(f"{int(value * 100)} %")

    def _on_done(self, project):
        self.project = project
        self.worker.wait()
        self.accept()

    def _on_failed(self, message: str):
        self.error = message
        self.worker.wait()
        self.reject()

    def _cancel(self):
        self.cancel_btn.setEnabled(False)
        self.label.setText("Arrêt en cours…")
        self.job.cancel_event.set()

    def reject(self):
        if self.worker.isRunning():
            self._cancel()
            return
        super().reject()


class SpeakersDialog(QDialog):
    """Renommer les intervenants et regrouper deux voix attribuées à tort à deux personnes."""

    def __init__(self, project: Project, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Intervenants")
        self.project = project
        self.ids = project.speaker_ids()
        self.names: dict[str, QLineEdit] = {}
        self.merges: dict[str, QComboBox] = {}

        grid = QGridLayout()
        grid.addWidget(QLabel("<b>Nom</b>"), 0, 1)
        grid.addWidget(QLabel("<b>Répliques</b>"), 0, 2)
        grid.addWidget(QLabel("<b>C'est en fait…</b>"), 0, 3)
        for row, sid in enumerate(self.ids, 1):
            swatch = QLabel("●")
            swatch.setStyleSheet(f"color:{project.speaker_color(sid)}; font-size:18px;")
            edit = QLineEdit(project.speaker_name(sid))
            count = sum(1 for t in project.turns if t.speaker == sid)
            merge = QComboBox()
            merge.addItem("—", "")
            for other in self.ids:
                if other != sid:
                    merge.addItem(project.speaker_name(other), other)
            merge.setToolTip("Si la même personne a été reconnue comme deux intervenants, regroupe-les ici.")
            grid.addWidget(swatch, row, 0)
            grid.addWidget(edit, row, 1)
            grid.addWidget(QLabel(str(count)), row, 2, alignment=Qt.AlignCenter)
            grid.addWidget(merge, row, 3)
            self.names[sid] = edit
            self.merges[sid] = merge

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Appliquer")
        buttons.button(QDialogButtonBox.Cancel).setText("Annuler")
        buttons.accepted.connect(self._apply)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(grid)
        layout.addWidget(buttons)

    def _apply(self):
        for sid, edit in self.names.items():
            self.project.rename_speaker(sid, edit.text())
        targets = {sid: combo.currentData() for sid, combo in self.merges.items() if combo.currentData()}
        for sid, target in targets.items():
            # On suit la chaîne (A -> B -> C) sans boucler.
            seen = {sid}
            while target in targets and target not in seen:
                seen.add(target)
                target = targets[target]
            if target == sid:
                continue
            for turn in self.project.turns:
                if turn.speaker == sid:
                    turn.speaker = target
            self.project.speakers.pop(sid, None)
        self.accept()


class FindReplaceDialog(QDialog):
    def __init__(self, editor, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Rechercher et remplacer")
        self.editor = editor
        self.find = QLineEdit()
        self.replace = QLineEdit()
        self.case = QCheckBox("Respecter les majuscules")
        self.status = QLabel("")
        self.status.setObjectName("hint")
        next_btn = QPushButton("Suivant")
        next_btn.setDefault(True)
        next_btn.clicked.connect(self._next)
        all_btn = QPushButton("Tout remplacer")
        all_btn.clicked.connect(self._replace_all)
        close = QPushButton("Fermer")
        close.clicked.connect(self.close)
        form = QFormLayout()
        form.addRow("Rechercher", self.find)
        form.addRow("Remplacer par", self.replace)
        row = QHBoxLayout()
        row.addWidget(self.case)
        row.addStretch()
        for b in (next_btn, all_btn, close):
            row.addWidget(b)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addLayout(row)
        layout.addWidget(self.status)

    def _next(self):
        found = self.editor.find_next(self.find.text(), self.case.isChecked())
        self.status.setText("" if found else "Aucun résultat.")

    def _replace_all(self):
        n = self.editor.replace_all(self.find.text(), self.replace.text(), self.case.isChecked())
        self.status.setText(f"{n} remplacement(s).")
        if n:
            self.editor.modified.emit()


class ExportOptionsDialog(QDialog):
    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Options d'export")
        self.timestamps = QCheckBox("Afficher les horodatages")
        self.timestamps.setChecked(True)
        self.names = QCheckBox("Afficher le nom de l'intervenant dans chaque sous-titre")
        layout = QVBoxLayout(self)
        if kind in (".docx", ".txt"):
            layout.addWidget(self.timestamps)
        else:
            layout.addWidget(self.names)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Exporter")
        buttons.button(QDialogButtonBox.Cancel).setText("Annuler")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def options(self, kind: str) -> dict:
        if kind in (".docx", ".txt"):
            return {"timestamps": self.timestamps.isChecked()}
        return {"speaker_names": self.names.isChecked()}


# ---------------------------------------------------------------- file d'attente de nuit

AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".wma", ".amr", ".3gp",
                    ".mp4", ".mov", ".mkv", ".avi", ".webm"}


class QueueWorker(QThread):
    item_started = Signal(int)
    item_progress = Signal(int, str, float)
    item_done = Signal(int, str)       # indice, chemin du projet enregistré
    item_failed = Signal(int, str)

    def __init__(self, items: list[dict], parent=None):
        super().__init__(parent)
        self.items = items
        self.cancel_event = engine.threading.Event()

    def run(self):
        from .app import default_project_path

        for i, item in enumerate(self.items):
            if self.cancel_event.is_set():
                break
            if item.get("state") == "done":
                continue
            self.item_started.emit(i)
            job = engine.Job(item["audio"], item["settings"], cancel_event=self.cancel_event)
            try:
                project = engine.run(job, lambda text, value, i=i: self.item_progress.emit(i, text, value))
                project.person = item.get("person", "")
                project.title = item.get("title", "")
                project.date = item.get("date", "")
                path = default_project_path(item["audio"])
                project.save(path)
            except engine.Cancelled:
                self.item_failed.emit(i, "Annulé")
                break
            except Exception as exc:
                self.item_failed.emit(i, str(exc).split("\n")[0])
                continue
            self.item_done.emit(i, path)


class QueueDialog(QDialog):
    """Plusieurs enregistrements transcrits l'un après l'autre (idéal pendant la nuit)."""

    project_ready = Signal(str, str)  # chemin du projet, identifiant de la personne

    def __init__(self, library, settings: engine.Settings, parent=None, files: list[str] | None = None,
                 person_id: str | None = None):
        super().__init__(parent)
        self.library = library
        self.base_settings = settings
        self.items: list[dict] = []
        self.worker: QueueWorker | None = None
        layout = _dialog_frame(self, "File d'attente de nuit",
                               "Ajoute les enregistrements de la semaine : ils seront transcrits l'un après "
                               "l'autre, puis rangés chez la bonne personne.", "queue")
        self.setMinimumSize(860, 600)

        top = QHBoxLayout()
        top.setSpacing(12)
        self.person = person_combo(library, person_id)
        self.speakers = Segmented(SPEAKER_CHOICES[:5], settings.num_speakers if settings.num_speakers else 2)
        top.addLayout(_field("Ranger chez", self.person), 2)
        top.addLayout(_field("Personnes qui parlent", self.speakers), 3)
        layout.addLayout(top)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Enregistrement", "Personne", "Titre de la séance", "État"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        layout.addWidget(self.table, 1)

        tools = QHBoxLayout()
        self.add_btn = button("Ajouter des enregistrements…", icon_name="plus")
        self.add_btn.clicked.connect(self._browse)
        self.remove_btn = button("Retirer la ligne")
        self.remove_btn.clicked.connect(self._remove)
        tools.addWidget(self.add_btn)
        tools.addWidget(self.remove_btn)
        tools.addStretch()
        self.shutdown = QCheckBox("Éteindre l'ordinateur à la fin")
        tools.addWidget(self.shutdown)
        layout.addLayout(tools)

        self.overall = QProgressBar()
        self.overall.setRange(0, 1000)
        self.overall.setFixedHeight(10)
        self.status = label("Ajoute des enregistrements, puis lance la file.", "muted", True)
        layout.addWidget(self.overall)
        layout.addWidget(self.status)

        buttons, self.start_btn, self.close_btn = _buttons("Lancer la file", "Fermer", "wave")
        self.start_btn.clicked.connect(self._start)
        self.close_btn.clicked.connect(self.close)
        layout.addLayout(buttons)
        if files:
            self.add_files(files)

    # ----- contenu -----
    def _browse(self):
        from PySide6.QtWidgets import QFileDialog

        from .app import AUDIO_FILTER

        paths, _ = QFileDialog.getOpenFileNames(self, "Choisir des enregistrements", "", AUDIO_FILTER)
        self.add_files(paths)

    def add_files(self, paths: list[str]) -> None:
        pid = resolve_person(self.person, self.library, self) if self.person.currentData() == NEW_PERSON else self.person.currentData()
        if pid is None:
            pid = ""
        if pid:
            self.person.blockSignals(True)
            self.person.clear()
            for p in sorted(self.library.persons, key=lambda p: p.name.lower()):
                self.person.addItem(p.name, p.id)
            self.person.addItem("Ne pas ranger pour l'instant", "")
            self.person.addItem("+ Nouvelle personne…", NEW_PERSON)
            self.person.setCurrentIndex(max(0, self.person.findData(pid)))
            self.person.blockSignals(False)
        for path in paths:
            if Path(path).suffix.lower() not in AUDIO_EXTENSIONS or any(it["audio"] == path for it in self.items):
                continue
            person = self.library.get(pid) if pid else None
            n = len(person.sessions) + 1 + sum(1 for it in self.items if it["person"] == pid) if person else 0
            item = {"audio": path, "person": pid, "title": f"Séance {n}" if person else Path(path).stem,
                    "date": "", "state": "waiting"}
            self.items.append(item)
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(Path(path).name))
            self.table.setItem(row, 1, QTableWidgetItem(person.name if person else "—"))
            self.table.setItem(row, 2, QTableWidgetItem(item["title"]))
            self.table.setItem(row, 3, QTableWidgetItem("En attente"))
            for col in (0, 1, 3):
                self.table.item(row, col).setFlags(self.table.item(row, col).flags() & ~Qt.ItemIsEditable)
        self._update_status()

    def _remove(self):
        if self.worker and self.worker.isRunning():
            return
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.table.removeRow(r)
            del self.items[r]
        self._update_status()

    def _update_status(self):
        waiting = sum(1 for it in self.items if it["state"] == "waiting")
        self.start_btn.setEnabled(waiting > 0 and not (self.worker and self.worker.isRunning()))
        if not (self.worker and self.worker.isRunning()):
            self.status.setText(f"{waiting} enregistrement(s) en attente." if self.items else
                                "Ajoute des enregistrements, puis lance la file.")

    # ----- traitement -----
    def _start(self):
        for row, item in enumerate(self.items):
            item["title"] = self.table.item(row, 2).text().strip() or item["title"]
            item["settings"] = engine.Settings(language=self.base_settings.language, quality=self.base_settings.quality,
                                               num_speakers=self.speakers.value())
        self.worker = QueueWorker(self.items, self)
        self.worker.item_started.connect(lambda i: self._set_state(i, "En cours…", "running"))
        self.worker.item_progress.connect(self._on_progress)
        self.worker.item_done.connect(self._on_done)
        self.worker.item_failed.connect(lambda i, msg: self._set_state(i, f"Échec : {msg}", "failed"))
        self.worker.finished.connect(self._on_finished)
        self.start_btn.setEnabled(False)
        self.add_btn.setEnabled(False)
        self.close_btn.setText("Arrêter")
        self.worker.start()

    def _set_state(self, i: int, text: str, state: str):
        self.items[i]["state"] = state
        self.table.item(i, 3).setText(text)

    def _on_progress(self, i: int, text: str, value: float):
        done = sum(1 for it in self.items if it["state"] in ("done", "failed"))
        total = max(1, len(self.items))
        if value >= 0:
            self.overall.setValue(int((done + value) / total * 1000))
            self.table.item(i, 3).setText(f"{int(value * 100)} %")
        self.status.setText(f"{Path(self.items[i]['audio']).name} — {text}")

    def _on_done(self, i: int, path: str):
        self._set_state(i, "Terminé ✓", "done")
        if self.items[i]["person"]:
            self.library.add_session(self.items[i]["person"], path)
        self.project_ready.emit(path, self.items[i]["person"])

    def _on_finished(self):
        done = sum(1 for it in self.items if it["state"] == "done")
        failed = sum(1 for it in self.items if it["state"] == "failed")
        self.overall.setValue(1000)
        self.status.setText(f"File terminée : {done} transcription(s) prête(s)" + (f", {failed} en échec." if failed else "."))
        self.close_btn.setText("Fermer")
        self.add_btn.setEnabled(True)
        self._update_status()
        if self.shutdown.isChecked() and done and not self.worker.cancel_event.is_set():
            import subprocess
            import sys

            if sys.platform == "win32":
                subprocess.Popen(["shutdown", "/s", "/t", "120", "/c",
                                  "IntemporelAudioScrib : file terminée, extinction dans 2 minutes."])
                self.status.setText(self.status.text() + "  L'ordinateur s'éteindra dans 2 minutes.")
                cancel = button("Annuler l'extinction")
                cancel.clicked.connect(lambda: (subprocess.Popen(["shutdown", "/a"]), cancel.setEnabled(False)))
                self.layout().insertWidget(self.layout().count() - 1, cancel)

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            from PySide6.QtWidgets import QMessageBox

            if QMessageBox.question(self, "File d'attente", "Arrêter la file en cours ?") != QMessageBox.Yes:
                event.ignore()
                return
            self.worker.cancel_event.set()
            self.worker.wait(30000)
        event.accept()

    def close(self):
        return super().close()


# ---------------------------------------------------------------- exports pour le livre

class BookExportDialog(QDialog):
    """Options du manuscrit, de l'export par thème ou des citations."""

    TITLES = {
        "manuscript": ("Manuscrit", "Texte continu, sans horodatage, prêt pour l'écriture", "book"),
        "themes": ("Passages par thème", "Un chapitre par thème, dans l'ordre des séances", "tag"),
        "quotes": ("Citations", "Les passages marqués d'une étoile", "doc"),
    }

    def __init__(self, kind: str, sessions, themes: list[str], parent=None):
        super().__init__(parent)
        from ..book import QUESTION_MODES, guess_narrators, speaker_names

        self.kind = kind
        title, sub, ico = self.TITLES[kind]
        n = len(sessions)
        layout = _dialog_frame(self, title, f"{sub} — {n} séance{'s' if n > 1 else ''}", ico)
        self.setMinimumWidth(560)
        self.narrators: dict[str, QCheckBox] = {}
        self.theme_boxes: dict[str, QCheckBox] = {}
        if kind == "manuscript":
            guess = guess_narrators(sessions)
            box = QVBoxLayout()
            for name in speaker_names(sessions):
                cb = QCheckBox(name)
                cb.setChecked(name in guess)
                self.narrators[name] = cb
                box.addWidget(cb)
            layout.addLayout(_field("Paroles à garder (la personne interrogée)", box))
            self.questions = QComboBox()
            for key, text in QUESTION_MODES.items():
                self.questions.addItem(text, key)
            layout.addLayout(_field("Questions de l'intervieweuse", self.questions))
        if kind == "themes":
            grid = QGridLayout()
            used = {t for s in sessions for turn in s.project.turns for t in turn.tags}
            for i, t in enumerate([t for t in themes if t in used] + sorted(used - set(themes))):
                cb = QCheckBox(t)
                cb.setChecked(True)
                self.theme_boxes[t] = cb
                grid.addWidget(cb, i // 3, i % 3)
            if not self.theme_boxes:
                grid.addWidget(label("Aucun passage n'a encore de thème : utilise « + Thème » sous les répliques.", "muted", True), 0, 0)
            layout.addLayout(_field("Thèmes à inclure", grid))
        self.clean = QCheckBox("Nettoyer le texte parlé (« euh », mots répétés)")
        self.clean.setChecked(kind == "manuscript")
        layout.addWidget(self.clean)
        layout.addWidget(label("La transcription mot à mot n'est pas modifiée : seul le document exporté est nettoyé.", "muted", True))
        buttons, ok, cancel = _buttons("Exporter en Word", ok_icon="download")
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        layout.addLayout(buttons)

    def options(self) -> dict:
        opts = {"clean": self.clean.isChecked()}
        if self.kind == "manuscript":
            opts["narrators"] = {n for n, cb in self.narrators.items() if cb.isChecked()}
            opts["questions"] = self.questions.currentData()
        if self.kind == "themes":
            opts["themes"] = [t for t, cb in self.theme_boxes.items() if cb.isChecked()] or None
        return opts
