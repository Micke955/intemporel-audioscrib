"""Lexique des raccourcis clavier (menu Aide), avec recherche, et réglage des touches
(y compris une pédale de transcription qui se comporte comme un clavier)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QDialog, QFrame, QGridLayout, QHBoxLayout, QKeySequenceEdit, QLabel, QMessageBox, QScrollArea, QVBoxLayout, QWidget,
)

from . import theme
from .dialogs import _dialog_frame
from .widgets import button, label

# (groupe, [(touches par défaut, action, précision, identifiant si la touche est modifiable)])
RACCOURCIS: list[tuple[str, list[tuple[str, str, str, str]]]] = [
    ("Écoute", [
        ("Échap", "Lecture / pause", "reprend une seconde avant l'arrêt, pour ne rien rater", "lecture"),
        ("Ctrl+Espace", "Lecture / pause", "même chose, si Échap est déjà pris", "lecture2"),
        ("F1", "Reculer de 3 secondes", "", "reculer"),
        ("F2", "Avancer de 3 secondes", "", "avancer"),
        ("F5", "Réécouter la réplique en cours", "depuis son début", "reecouter"),
        ("F6", "Ralenti (× 0,75) / vitesse normale", "sans rendre la voix grave", "ralenti"),
        ("", "Pédale : lecture tant que la touche est enfoncée", "à régler dans Aide → Personnaliser", "maintien"),
        ("Ctrl+B", "Audio nettoyé / original", "comparaison avant / après, à la même position", "avant_apres"),
    ]),
    ("Correction du texte", [
        ("Ctrl+Entrée", "Couper la réplique au curseur", "", ""),
        ("Ctrl+Maj+Entrée", "Fusionner avec la réplique suivante", "", ""),
        ("Alt+↓", "Le texte après le curseur va à la réplique suivante", "quand le changement de personne est mal placé", ""),
        ("Alt+↑", "Le texte avant le curseur va à la réplique précédente", "", ""),
        ("Ctrl+Z / Ctrl+Y", "Annuler / rétablir", "frappe, coupe, fusion, intervenant, thème, citation, note…", ""),
        ("F3", "Mot à vérifier suivant", "le sélectionne et le fait écouter", "mot_suivant"),
        ("Maj+F3", "Mot à vérifier précédent", "", "mot_precedent"),
        ("F4", "Ce mot est juste, passer au suivant", "il n'est plus souligné", "mot_juste"),
        ("Ctrl+Maj+I", "Insérer [inaudible] à l'heure de lecture", "retrouvé ensuite avec F3", "inaudible"),
        ("Clic droit sur un mot rouge", "Corriger l'orthographe", "suggestions, ajouter au dictionnaire", ""),
    ]),
    ("Recherche et intervenants", [
        ("Ctrl+F", "Rechercher dans la séance", "Entrée : résultat suivant", "rechercher"),
        ("Ctrl+H", "Rechercher et remplacer", "", "remplacer"),
        ("Ctrl+I", "Renommer ou regrouper les intervenants", "", "intervenants"),
    ]),
    ("Nettoyage audio", [
        ("Ctrl+L", "Nettoyage audio", "bruits de fond, toux, volume…", "nettoyage"),
        ("Ctrl+K", "Atténuer un passage (toux, bruit)", "autour de la position de lecture", "attenuer"),
        ("Ctrl+M", "Montage audio", "couper ou rendre muet un intervenant, musique de fond", "montage"),
    ]),
    ("Fichiers et navigation", [
        ("Ctrl+N", "Transcrire un enregistrement", "", "nouvelle"),
        ("Ctrl+O", "Ouvrir une transcription", "", "ouvrir"),
        ("Ctrl+S", "Enregistrer", "enregistrement automatique chaque minute", "enregistrer"),
        ("Ctrl+Maj+S", "Enregistrer sous", "", "enregistrer_sous"),
        ("Ctrl+Origine", "Revenir à l'accueil", "hors d'une zone de texte (dedans : début du texte)", "accueil"),
        ("Ctrl+/", "Ce lexique des raccourcis", "", "raccourcis"),
        ("Alt+F4", "Quitter", "", ""),
    ]),
    ("À la souris", [
        ("Clic sur l'heure", "Écouter à partir de cette réplique", "", ""),
        ("Clic sur la forme d'onde", "Écouter à partir de ce moment", "", ""),
        ("Glisser sur la forme d'onde", "Choisir un passage à atténuer", "toux, bruit…", ""),
        ("Clic droit sur la forme d'onde", "Rétablir un passage, atténuer, écouter", "", ""),
        ("Clic droit sur le texte", "Couper, fusionner, déplacer du texte", "", ""),
        ("Clic sur le nom", "Changer l'intervenant de la réplique", "", ""),
    ]),
]


def texte_touches(portable: str) -> str:
    """« Ctrl+Shift+S » -> « Ctrl+Maj+S » (noms de touches en français)."""
    if not portable:
        return ""
    text = QKeySequence(portable).toString(QKeySequence.NativeText) or portable
    for en, fr in (("Shift", "Maj"), ("Space", "Espace"), ("Esc", "Échap"), ("Home", "Origine"), ("Return", "Entrée"),
                   ("Enter", "Entrée"), ("Del", "Suppr"), ("PgUp", "Page préc."), ("PgDown", "Page suiv.")):
        text = text.replace(en, fr)
    return text


def touches(text: str) -> QLabel:
    """Touches affichées comme des petites touches de clavier."""
    if not text:
        lab = QLabel(f'<span style="color:{theme.MUTED};">non réglée</span>')
        lab.setTextFormat(Qt.RichText)
        return lab
    parts = []
    for combo in text.split(" / "):
        keys = combo.split("+") if not combo.startswith(("Clic", "Glisser")) else [combo]
        parts.append("+".join(
            f'<span style="background:{theme.RAISED}; border:1px solid {theme.LINE}; border-radius:2px; '
            f'padding:2px 7px; font-family:\'{theme.mono_family()}\'; color:{theme.VIOLET_SOFT};">&nbsp;{k}&nbsp;</span>'
            for k in keys))
    lab = QLabel("&nbsp;/&nbsp;".join(parts))
    lab.setTextFormat(Qt.RichText)
    return lab


class RaccourcisDialog(QDialog):
    def __init__(self, parent=None, actuels: dict[str, str] | None = None):
        super().__init__(parent)
        self.setWindowTitle("Raccourcis clavier")
        self.setMinimumSize(800, 700)
        layout = _dialog_frame(self, "Raccourcis clavier", "Pour corriger vite, les mains sur le clavier. "
                                                           "Tape un mot pour filtrer (par exemple « lecture »).", "keyboard")
        from .pages import search_field

        self.search = search_field("Filtrer les raccourcis…")
        self.search.textChanged.connect(self.filtrer)
        layout.addWidget(self.search)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("page")
        self.col = QVBoxLayout(body)
        self.col.setContentsMargins(0, 0, 8, 0)
        self.col.setSpacing(14)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        self.rows: list[tuple[QWidget, str, QWidget]] = []
        for group, items in RACCOURCIS:
            card = QFrame()
            card.setObjectName("card")
            g = QVBoxLayout(card)
            g.setContentsMargins(16, 12, 16, 12)
            g.setSpacing(6)
            title = label(group.upper(), "section")
            g.addWidget(title)
            grid = QGridLayout()
            grid.setHorizontalSpacing(18)
            grid.setVerticalSpacing(8)
            grid.setColumnMinimumWidth(0, 240)
            grid.setColumnStretch(1, 1)
            for r, (keys, action, note, sid) in enumerate(items):
                if sid and actuels is not None and sid in actuels:
                    keys = texte_touches(actuels[sid])
                k = touches(keys)
                text = QLabel(action + (f'<br><span style="color:{theme.MUTED}; font-size:9pt;">{note}</span>' if note else ""))
                text.setTextFormat(Qt.RichText)
                text.setWordWrap(True)
                grid.addWidget(k, r, 0, Qt.AlignTop)
                grid.addWidget(text, r, 1)
                self.rows.append((k, f"{group} {keys} {action} {note}".lower(), text))
            g.addLayout(grid)
            self.rows.append((card, "", title))
            self.col.addWidget(card)
        self.col.addStretch()
        bottom = QHBoxLayout()
        perso = button("Personnaliser…", icon_name="keyboard", kind="ghost")
        perso.clicked.connect(self._personnaliser)
        bottom.addWidget(perso)
        bottom.addStretch()
        close = button("Fermer", kind="primary")
        close.clicked.connect(self.accept)
        bottom.addWidget(close)
        layout.addLayout(bottom)

    def _personnaliser(self):
        win = self.parent()
        if win is not None and hasattr(win, "customize_shortcuts"):
            self.accept()
            win.customize_shortcuts()

    def filtrer(self, text: str):
        q = text.strip().lower()
        pending = []
        for w, hay, other in self.rows:
            if hay == "":
                visible_any = False
                for kw, h, tw in pending:
                    show = not q or q in h
                    kw.setVisible(show)
                    tw.setVisible(show)
                    visible_any |= show
                w.setVisible(visible_any)
                pending = []
            else:
                pending.append((w, hay, other))

    def visibles(self) -> int:
        return sum(1 for w, hay, _ in self.rows if hay and not w.isHidden())


class PersonnaliserDialog(QDialog):
    """Choisir ses touches. Une pédale de transcription réglée en « mode clavier » (ou avec
    le logiciel de son fabricant) envoie des touches : il suffit d'appuyer dessus ici."""

    def __init__(self, window):
        super().__init__(window)
        self.window_ = window
        self.setWindowTitle("Personnaliser les raccourcis")
        self.setMinimumSize(780, 720)
        layout = _dialog_frame(self, "Personnaliser les raccourcis", "Clique dans une case puis appuie sur la touche "
                               "voulue (ou sur la pédale). « Aucune » retire la touche.", "keyboard")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("page")
        grid = QGridLayout(body)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(0, 1)
        self.edits: dict[str, QKeySequenceEdit] = {}
        for r, (sid, (lab, default)) in enumerate(window.RACCOURCIS_DEFAUT.items()):
            grid.addWidget(QLabel(lab), r, 0)
            edit = QKeySequenceEdit(QKeySequence(window.raccourci(sid)))
            try:
                edit.setMaximumSequenceLength(1)
            except AttributeError:
                pass
            edit.setFixedWidth(190)
            grid.addWidget(edit, r, 1)
            clear = button("Aucune", kind="flat")
            clear.clicked.connect(edit.clear)
            grid.addWidget(clear, r, 2)
            reset = button("Par défaut", kind="flat")
            reset.setToolTip(f"Par défaut : {texte_touches(default) or 'aucune'}")
            reset.clicked.connect(lambda _=False, e=edit, d=default: e.setKeySequence(QKeySequence(d)))
            grid.addWidget(reset, r, 3)
            self.edits[sid] = edit
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        layout.addWidget(label("Fixes (zone de texte) : Ctrl+Entrée, Ctrl+Maj+Entrée, Alt+↓, Alt+↑, Ctrl+Z, Ctrl+Y.",
                               "muted", True))
        bottom = QHBoxLayout()
        all_reset = button("Tout remettre par défaut", kind="ghost")
        all_reset.clicked.connect(self._tout_defaut)
        bottom.addWidget(all_reset)
        bottom.addStretch()
        cancel = button("Annuler")
        cancel.clicked.connect(self.reject)
        bottom.addWidget(cancel)
        ok = button("Enregistrer", kind="primary")
        ok.clicked.connect(self._enregistrer)
        bottom.addWidget(ok)
        layout.addLayout(bottom)

    def _tout_defaut(self):
        for sid, edit in self.edits.items():
            edit.setKeySequence(QKeySequence(self.window_.RACCOURCIS_DEFAUT[sid][1]))

    def valeurs(self) -> dict[str, str]:
        return {sid: e.keySequence().toString(QKeySequence.PortableText) for sid, e in self.edits.items()}

    def _enregistrer(self):
        vals = self.valeurs()
        fixes = {"Ctrl+Return", "Ctrl+Shift+Return", "Alt+Down", "Alt+Up", "Ctrl+Z", "Ctrl+Y"}
        seen: dict[str, str] = {}
        for sid, key in vals.items():
            if not key:
                continue
            lab = self.window_.RACCOURCIS_DEFAUT[sid][0]
            if key in fixes:
                QMessageBox.warning(self, "Raccourcis", f"{texte_touches(key)} est déjà utilisé dans la zone de texte "
                                    f"(« {lab} »). Choisis une autre touche.")
                return
            if key in seen:
                QMessageBox.warning(self, "Raccourcis", f"{texte_touches(key)} est utilisé deux fois : « {seen[key]} » "
                                    f"et « {lab} ».")
                return
            seen[key] = lab
        for sid, key in vals.items():
            if key == self.window_.RACCOURCIS_DEFAUT[sid][1]:
                self.window_.settings.remove(f"raccourcis/{sid}")
            else:
                self.window_.settings.setValue(f"raccourcis/{sid}", key)
        self.accept()
