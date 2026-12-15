"""Données d'un projet de transcription : intervenants, répliques et mots horodatés.

Un projet est enregistré au format JSON (extension .scrib) à côté de l'enregistrement.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

FORMAT_VERSION = 1
PROJECT_SUFFIX = ".scrib"

# Couleurs des intervenants dans l'éditeur (lisibles sur fond sombre) : rose poudré,
# terracotta, vert-de-gris, puis des teintes de la même famille.
SPEAKER_COLORS = [
    "#D9A7A0", "#C97A63", "#95B3A6", "#C9B37A", "#9FB0C8", "#C08A9B", "#A9BF8E", "#B5B1A8",
]
# Mêmes teintes, plus foncées, pour les documents imprimés sur fond blanc.
DOC_COLORS = [
    "#A0605A", "#9A4A35", "#4F7A6A", "#8A7535", "#4A6070", "#6E3B49", "#5F7A45", "#6A675E",
]


# En dessous de cette confiance (probabilité donnée par Whisper), un mot est « à vérifier ».
DOUTEUX = 0.5


@dataclass
class Word:
    start: float
    end: float
    text: str
    prob: float = 1.0      # confiance de la reconnaissance (1 = sûr, ou vérifié / corrigé)

    @property
    def douteux(self) -> bool:
        return self.prob < DOUTEUX

    def to_list(self) -> list:
        base = [round(self.start, 3), round(self.end, 3), self.text]
        return base + [round(self.prob, 3)] if self.prob < 0.999 else base

    @classmethod
    def from_list(cls, data) -> "Word":
        return cls(float(data[0]), float(data[1]), str(data[2]), float(data[3]) if len(data) > 3 else 1.0)


@dataclass
class Turn:
    """Une réplique : un intervenant qui parle sans interruption."""

    speaker: str
    start: float
    end: float
    text: str
    words: list[Word] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)   # thèmes (Enfance, École…)
    star: bool = False                              # passage à citer
    note: str = ""                                  # note de l'intervieweuse

    def words_match_text(self) -> bool:
        """Vrai si le texte n'a pas été corrigé depuis la transcription (mots encore fiables)."""
        if not self.words:
            return False
        return normalize(" ".join(w.text for w in self.words)) == normalize(self.text)

    def set_text(self, text: str) -> None:
        """Nouveau texte (correction à la main) : les mots inchangés gardent leur horodatage
        et leur confiance ; les mots corrigés reçoivent un horodatage estimé et deviennent
        « vérifiés ». Ainsi les mots restent alignés sur le texte après correction."""
        old_text = self.text
        self.text = text
        if not self.words or normalize(text) == normalize(old_text):
            return
        if normalize(" ".join(w.text for w in self.words)) != normalize(old_text):
            return  # mots déjà désynchronisés : on ne devine pas
        import difflib

        old = self.words
        new_tokens = text.split()
        sm = difflib.SequenceMatcher(a=[w.text.strip() for w in old], b=new_tokens, autojunk=False)
        out: list[Word] = []
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                out.extend(old[i1:i2])
            elif j2 > j1:
                if i2 > i1:
                    a, b = old[i1].start, old[i2 - 1].end
                else:  # mots ajoutés entre deux mots existants
                    a = out[-1].end if out else (old[i1].start if i1 < len(old) else self.start)
                    b = old[i1].start if i1 < len(old) else max(a, self.end)
                    b = max(a, b)
                step = (b - a) / (j2 - j1)
                for k, tok in enumerate(new_tokens[j1:j2]):
                    out.append(Word(a + k * step, a + (k + 1) * step, " " + tok, 1.0))
        self.words = out

    def to_dict(self) -> dict:
        return {
            "speaker": self.speaker,
            "start": round(self.start, 3),
            "end": round(self.end, 3),
            "text": self.text,
            "words": [w.to_list() for w in self.words],
            **({"tags": self.tags} if self.tags else {}),
            **({"star": True} if self.star else {}),
            **({"note": self.note} if self.note else {}),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Turn":
        return cls(
            speaker=str(data["speaker"]),
            start=float(data["start"]),
            end=float(data["end"]),
            text=str(data.get("text", "")),
            words=[Word.from_list(w) for w in data.get("words", [])],
            tags=[str(t) for t in data.get("tags", [])],
            star=bool(data.get("star", False)),
            note=str(data.get("note", "")),
        )


@dataclass
class Project:
    audio_path: str = ""
    language: str = "fr"
    speakers: dict[str, str] = field(default_factory=dict)  # identifiant -> nom affiché
    turns: list[Turn] = field(default_factory=list)
    duration: float = 0.0
    title: str = ""        # titre de la séance (ex. « Séance 2 — l'école »)
    person: str = ""       # identifiant de la personne dans la bibliothèque
    date: str = ""         # date de l'entretien (AAAA-MM-JJ)
    # Nettoyage audio (non destructif) : {"reglages": {...}, "fichier": chemin, "moteur": ..., "date": ...}
    cleaning: dict = field(default_factory=dict)
    # Passages baissés à la main (toux…) : [[début, fin], …] en secondes
    attenuations: list = field(default_factory=list)
    montage: dict = field(default_factory=dict)

    # ---------- intervenants ----------
    def speaker_ids(self) -> list[str]:
        ids = list(self.speakers)
        for t in self.turns:
            if t.speaker not in ids:
                ids.append(t.speaker)
        return ids

    def speaker_name(self, speaker_id: str) -> str:
        return self.speakers.get(speaker_id) or default_speaker_name(speaker_id)

    def speaker_color(self, speaker_id: str, document: bool = False) -> str:
        ids = self.speaker_ids()
        index = ids.index(speaker_id) if speaker_id in ids else 0
        palette = DOC_COLORS if document else SPEAKER_COLORS
        return palette[index % len(palette)]

    def rename_speaker(self, speaker_id: str, name: str) -> None:
        self.speakers[speaker_id] = name.strip() or default_speaker_name(speaker_id)

    def add_speaker(self) -> str:
        ids = self.speaker_ids()
        n = 1
        while f"S{n}" in ids:
            n += 1
        new_id = f"S{n}"
        self.speakers[new_id] = default_speaker_name(new_id)
        return new_id

    # ---------- répliques ----------
    def turn_at(self, seconds: float) -> int:
        """Indice de la réplique en cours à ce moment de l'audio (ou la précédente), -1 si aucune."""
        found = -1
        for i, t in enumerate(self.turns):
            if t.start <= seconds:
                found = i
            else:
                break
        return found

    def split_turn(self, index: int, char_pos: int) -> int:
        """Coupe la réplique au caractère indiqué. Renvoie l'indice de la nouvelle réplique."""
        turn = self.turns[index]
        left_text = turn.text[:char_pos].rstrip()
        right_text = turn.text[char_pos:].lstrip()
        if not left_text or not right_text:
            return index
        split_time = estimate_time_at(turn, char_pos)
        left_words: list[Word] = []
        right_words: list[Word] = []
        if turn.words_match_text():
            n_left = len(left_text.split())
            left_words, right_words = turn.words[:n_left], turn.words[n_left:]
            if right_words:
                split_time = right_words[0].start
        right = Turn(turn.speaker, split_time, turn.end, right_text, right_words, list(turn.tags), turn.star)
        turn.text, turn.end, turn.words = left_text, split_time, left_words
        self.turns.insert(index + 1, right)
        return index + 1

    def move_tail_to_next(self, index: int, char_pos: int) -> int:
        """Le texte après le curseur appartient à la réplique suivante (autre intervenant).
        Renvoie l'indice de la réplique qui l'a reçu."""
        if index + 1 >= len(self.turns):
            return index
        tail = self.split_turn(index, char_pos) if char_pos > 0 else index
        if tail == index and char_pos > 0:
            return index  # rien après le curseur
        self.turns[tail].speaker = self.turns[tail + 1].speaker
        self.merge_with_next(tail)
        return tail

    def move_head_to_prev(self, index: int, char_pos: int) -> int:
        """Le texte avant le curseur appartient à la réplique précédente."""
        if index == 0:
            return index
        turn = self.turns[index]
        if char_pos >= len(turn.text.rstrip()):
            turn.speaker = self.turns[index - 1].speaker
            self.merge_with_next(index - 1)
            return index - 1
        if self.split_turn(index, char_pos) == index:
            return index  # rien avant le curseur
        self.turns[index].speaker = self.turns[index - 1].speaker
        self.merge_with_next(index - 1)
        return index - 1

    def merge_with_next(self, index: int) -> None:
        if index + 1 >= len(self.turns):
            return
        a, b = self.turns[index], self.turns[index + 1]
        keep_words = a.words_match_text() and b.words_match_text()
        a.text = join_text(a.text, b.text)
        a.end = max(a.end, b.end)
        a.words = a.words + b.words if keep_words else []
        a.tags = a.tags + [t for t in b.tags if t not in a.tags]
        a.star = a.star or b.star
        a.note = join_text(a.note, b.note)
        del self.turns[index + 1]

    def display_title(self) -> str:
        return self.title or (Path(self.audio_path).stem if self.audio_path else "Transcription")

    def delete_turn(self, index: int) -> None:
        del self.turns[index]

    # ---------- fichier ----------
    def to_dict(self) -> dict:
        return {
            "format": "verbatim",
            "version": FORMAT_VERSION,
            "audio": self.audio_path,
            "language": self.language,
            "duration": round(self.duration, 3),
            "title": self.title,
            "person": self.person,
            "date": self.date,
            "speakers": self.speakers,
            "turns": [t.to_dict() for t in self.turns],
            **({"cleaning": self.cleaning} if self.cleaning else {}),
            **({"attenuations": self.attenuations} if self.attenuations else {}),
            **({"montage": self.montage} if self.montage else {}),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Project":
        if data.get("format") != "verbatim":
            raise ValueError("Ce fichier n'est pas un projet IntemporelAudioScrib.")
        return cls(
            audio_path=str(data.get("audio", "")),
            language=str(data.get("language", "fr")),
            speakers={str(k): str(v) for k, v in data.get("speakers", {}).items()},
            turns=[Turn.from_dict(t) for t in data.get("turns", [])],
            duration=float(data.get("duration", 0.0)),
            title=str(data.get("title", "")),
            person=str(data.get("person", "")),
            date=str(data.get("date", "")),
            cleaning=dict(data.get("cleaning") or {}),
            attenuations=[[float(a), float(b)] for a, b in data.get("attenuations") or []],
            montage=dict(data.get("montage") or {}),
        )

    def save(self, path: str | os.PathLike) -> None:
        path = Path(path)
        data = self.to_dict()
        # Chemin de l'audio relatif au projet quand c'est possible (projet déplaçable avec son audio).
        try:
            data["audio"] = os.path.relpath(self.audio_path, path.parent)
        except ValueError:
            data["audio"] = self.audio_path
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)

    @classmethod
    def load(cls, path: str | os.PathLike) -> "Project":
        path = Path(path)
        project = cls.from_dict(json.loads(path.read_text(encoding="utf-8")))
        if project.audio_path and not os.path.isabs(project.audio_path):
            project.audio_path = str((path.parent / project.audio_path).resolve())
        return project


# ---------- utilitaires ----------

def default_speaker_name(speaker_id: str) -> str:
    match = re.fullmatch(r"S(\d+)", speaker_id)
    return f"Intervenant {match.group(1)}" if match else speaker_id


def normalize(text: str) -> str:
    return " ".join(text.split()).strip()


def join_text(a: str, b: str) -> str:
    a, b = a.rstrip(), b.lstrip()
    if not a:
        return b
    if not b:
        return a
    return f"{a} {b}"


def estimate_time_at(turn: Turn, char_pos: int) -> float:
    """Moment approximatif correspondant à une position dans le texte d'une réplique."""
    if turn.words_match_text():
        consumed = 0
        for w in turn.words:
            consumed += len(w.text.strip()) + 1
            if consumed > char_pos:
                return w.start
        return turn.end
    length = max(len(turn.text), 1)
    ratio = min(max(char_pos / length, 0.0), 1.0)
    return turn.start + (turn.end - turn.start) * ratio


def format_time(seconds: float, millis: bool = False, sep: str = ".") -> str:
    """01:02:03 (ou 01:02:03.456 / 01:02:03,456)."""
    seconds = max(0.0, seconds)
    total_ms = int(round(seconds * 1000))
    h, rem = divmod(total_ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    base = f"{h:02d}:{m:02d}:{s:02d}"
    return f"{base}{sep}{ms:03d}" if millis else base


class Historique:
    """Annuler / rétablir pour toute la séance (texte, coupes, fusions, intervenants,
    thèmes, citations, notes). Chaque entrée est une photo de l'état avant la modification."""

    LIMITE = 200

    def __init__(self, project: "Project"):
        self.project = project
        self.passe: list[tuple[str, str]] = []    # (libellé, état JSON)
        self.futur: list[tuple[str, str]] = []

    def _etat(self) -> str:
        return json.dumps({"speakers": self.project.speakers, "turns": [t.to_dict() for t in self.project.turns]},
                          ensure_ascii=False)

    def _restaurer(self, etat: str) -> None:
        data = json.loads(etat)
        self.project.speakers = dict(data["speakers"])
        self.project.turns = [Turn.from_dict(t) for t in data["turns"]]

    def photo(self, libelle: str, etat: str | None = None) -> None:
        self.passe.append((libelle, etat if etat is not None else self._etat()))
        del self.passe[:-self.LIMITE]
        self.futur.clear()

    def annuler(self) -> str | None:
        if not self.passe:
            return None
        libelle, etat = self.passe.pop()
        self.futur.append((libelle, self._etat()))
        self._restaurer(etat)
        return libelle

    def retablir(self) -> str | None:
        if not self.futur:
            return None
        libelle, etat = self.futur.pop()
        self.passe.append((libelle, self._etat()))
        self._restaurer(etat)
        return libelle

    @property
    def prochain_annuler(self) -> str | None:
        return self.passe[-1][0] if self.passe else None

    @property
    def prochain_retablir(self) -> str | None:
        return self.futur[-1][0] if self.futur else None


def mots_douteux(turn: "Turn") -> list[tuple[int, int, "Word | None"]]:
    """(début, fin) dans le texte de chaque mot à vérifier de la réplique, et des marqueurs
    [inaudible …] (mot None : à compléter en réécoutant)."""
    import re as _re

    out: list = []
    tokens = list(_re.finditer(r"\S+", turn.text))
    if turn.words and len(tokens) == len(turn.words):
        out = [(m.start(), m.end(), w) for m, w in zip(tokens, turn.words) if w.douteux]
    for m in _re.finditer(r"\[inaudible[^\]]*\]", turn.text, _re.IGNORECASE):
        out.append((m.start(), m.end(), None))
    return sorted(out, key=lambda x: x[0])
