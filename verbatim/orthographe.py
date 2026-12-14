"""Vérification de l'orthographe française (dictionnaire de pyspellchecker), avec un
dictionnaire personnel (prénoms, noms de lieux, mots de patois…). Facultatif : sans le
paquet, la vérification est simplement désactivée."""
from __future__ import annotations

import re
from pathlib import Path

# mots en lettres (accents, ligatures), avec traits d'union ; l'apostrophe sépare (l'école -> l / école)
MOT = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿŒœÆæ]+(?:-[A-Za-zÀ-ÖØ-öø-ÿŒœÆæ]+)*")
MARQUEUR = re.compile(r"\[[^\]]*\]")  # [inaudible 0:09:35], [rires]…


class Orthographe:
    def __init__(self, perso: Path | None = None):
        from spellchecker import SpellChecker

        self.sp = SpellChecker(language="fr", distance=2)
        self.perso_path = perso
        self.perso: set[str] = set()
        if perso and perso.exists():
            self.perso = {w.strip().lower() for w in perso.read_text(encoding="utf-8").splitlines() if w.strip()}
        self.ignores: set[str] = set()
        self._cache: dict[str, bool] = {}

    def connu(self, mot: str) -> bool:
        low = mot.lower()
        if low in self._cache:
            return self._cache[low]
        ok = (low in self.perso or low in self.ignores or low in self.sp
              or ("-" in low and all(p in self.sp or p in self.perso for p in low.split("-") if p)))
        self._cache[low] = ok
        return ok

    def fautes(self, texte: str, exclure: set[str] = frozenset()) -> list[tuple[int, int]]:
        """Positions (début, fin) des mots inconnus. On ignore les mots avec une majuscule
        (noms propres, débuts de phrase), les lettres seules et les marqueurs entre crochets."""
        masque = [(m.start(), m.end()) for m in MARQUEUR.finditer(texte)]
        out = []
        for m in MOT.finditer(texte):
            w = m.group(0)
            if len(w) < 2 or w[0].isupper() or w.lower() in exclure:
                continue
            if any(a <= m.start() < b for a, b in masque):
                continue
            if not self.connu(w):
                out.append((m.start(), m.end()))
        return out

    def suggestions(self, mot: str, n: int = 5) -> list[str]:
        low = mot.lower()
        cands = self.sp.candidates(low) or set()
        cands = sorted((c for c in cands if c != low), key=lambda c: -self.sp.word_usage_frequency(c))[:n]
        if mot[:1].isupper():
            cands = [c[:1].upper() + c[1:] for c in cands]
        return cands

    def ajouter(self, mot: str) -> None:
        low = mot.lower()
        self.perso.add(low)
        self._cache[low] = True
        if self.perso_path:
            self.perso_path.parent.mkdir(parents=True, exist_ok=True)
            self.perso_path.write_text("\n".join(sorted(self.perso)) + "\n", encoding="utf-8")

    def ignorer(self, mot: str) -> None:
        self.ignores.add(mot.lower())
        self._cache[mot.lower()] = True


_instance: Orthographe | None = None
_echec = False


def instance() -> Orthographe | None:
    """Vérificateur partagé (chargé une fois), ou None si indisponible."""
    global _instance, _echec
    if _instance is None and not _echec:
        try:
            from .engine import data_dir

            _instance = Orthographe(data_dir() / "dictionnaire-perso.txt")
        except Exception as exc:
            _echec = True
            try:
                from .engine import log

                log(f"Vérification de l'orthographe indisponible : {exc!r}")
            except Exception:
                pass
    return _instance
