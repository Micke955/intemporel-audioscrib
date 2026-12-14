"""Bibliothèque : les personnes interrogées et leurs séances d'entretien.

Chaque transcription reste un fichier .scrib à côté de son enregistrement ; la
bibliothèque (un petit fichier JSON dans le dossier de données) se souvient de qui
est qui, dans quel ordre, et des thèmes utilisés.
"""
from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .model import Project

DEFAULT_THEMES = [
    "Enfance", "Famille", "Maison", "École", "Travail", "Amour & mariage",
    "Enfants", "Guerre", "Fêtes & traditions", "Voyages", "Santé", "Regrets & fiertés",
]


@dataclass
class Person:
    id: str
    name: str
    notes: str = ""
    birth: str = ""                 # année ou date de naissance, libre
    consent: bool = False           # autorisation de publication signée
    sessions: list[str] = field(default_factory=list)  # chemins des .scrib, dans l'ordre

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "notes": self.notes, "birth": self.birth,
                "consent": self.consent, "sessions": self.sessions}

    @classmethod
    def from_dict(cls, d: dict) -> "Person":
        return cls(str(d["id"]), str(d.get("name", "")), str(d.get("notes", "")), str(d.get("birth", "")),
                   bool(d.get("consent", False)), [str(s) for s in d.get("sessions", [])])

    def initials(self) -> str:
        parts = [p for p in re.split(r"[\s\-]+", self.name) if p]
        return "".join(p[0] for p in parts[:2]).upper() or "?"


@dataclass
class SearchHit:
    person: Person | None
    project_path: str
    session: str
    turn_index: int
    start: float
    speaker: str
    snippet: str


class Library:
    def __init__(self, path: str | os.PathLike):
        self.path = Path(path)
        self.persons: list[Person] = []
        self.themes: list[str] = list(DEFAULT_THEMES)
        self.load()

    # ---------- fichier ----------
    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        self.persons = [Person.from_dict(p) for p in data.get("persons", [])]
        self.themes = [str(t) for t in data.get("themes", DEFAULT_THEMES)]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        data = {"version": 1, "persons": [p.to_dict() for p in self.persons], "themes": self.themes}
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    # ---------- personnes ----------
    def add_person(self, name: str) -> Person:
        person = Person(uuid.uuid4().hex[:10], name.strip() or "Sans nom")
        self.persons.append(person)
        self.save()
        return person

    def get(self, person_id: str) -> Person | None:
        return next((p for p in self.persons if p.id == person_id), None)

    def remove_person(self, person_id: str) -> None:
        """Retire la personne de la bibliothèque (ses fichiers restent sur le disque)."""
        self.persons = [p for p in self.persons if p.id != person_id]
        self.save()

    def person_of(self, project_path: str) -> Person | None:
        key = _key(project_path)
        return next((p for p in self.persons if any(_key(s) == key for s in p.sessions)), None)

    # ---------- séances ----------
    def add_session(self, person_id: str, project_path: str) -> None:
        key = _key(project_path)
        for p in self.persons:
            p.sessions = [s for s in p.sessions if _key(s) != key]
        person = self.get(person_id)
        if person is not None:
            person.sessions.append(str(Path(project_path).resolve()))
        self.save()

    def remove_session(self, project_path: str) -> None:
        key = _key(project_path)
        for p in self.persons:
            p.sessions = [s for s in p.sessions if _key(s) != key]
        self.save()

    def move_session(self, person_id: str, project_path: str, delta: int) -> None:
        person = self.get(person_id)
        if not person:
            return
        keys = [_key(s) for s in person.sessions]
        key = _key(project_path)
        if key not in keys:
            return
        i = keys.index(key)
        j = max(0, min(len(person.sessions) - 1, i + delta))
        person.sessions.insert(j, person.sessions.pop(i))
        self.save()

    def existing_sessions(self, person: Person) -> list[str]:
        return [s for s in person.sessions if os.path.exists(s)]

    def load_sessions(self, person: Person) -> list[tuple[str, Project]]:
        out = []
        for path in self.existing_sessions(person):
            try:
                out.append((path, Project.load(path)))
            except Exception:
                continue
        return out

    # ---------- thèmes ----------
    def add_theme(self, theme: str) -> None:
        theme = theme.strip()
        if theme and theme not in self.themes:
            self.themes.append(theme)
            self.save()

    # ---------- recherche ----------
    def search(self, query: str, extra_paths: list[str] | None = None, limit: int = 300) -> list[SearchHit]:
        """Cherche dans toutes les séances (accents et majuscules ignorés)."""
        needle = fold(query.strip())
        if len(needle) < 2:
            return []
        seen, hits = set(), []
        owners = [(p, s) for p in self.persons for s in self.existing_sessions(p)]
        owners += [(None, s) for s in (extra_paths or []) if os.path.exists(s)]
        for person, path in owners:
            if _key(path) in seen:
                continue
            seen.add(_key(path))
            try:
                project = Project.load(path)
            except Exception:
                continue
            for i, turn in enumerate(project.turns):
                folded = fold(turn.text)
                pos = folded.find(needle)
                if pos < 0:
                    continue
                a, b = max(0, pos - 60), min(len(turn.text), pos + len(needle) + 80)
                snippet = ("…" if a else "") + turn.text[a:b].strip() + ("…" if b < len(turn.text) else "")
                hits.append(SearchHit(person, path, project.display_title(), i, turn.start,
                                      project.speaker_name(turn.speaker), snippet))
                if len(hits) >= limit:
                    return hits
        return hits


def fold(text: str) -> str:
    """minuscules sans accents, pour chercher « ecole » et trouver « École »."""
    import unicodedata

    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c)).replace("’", "'")


def _key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))
