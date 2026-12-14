"""Découpage en sous-titres (SRT et WebVTT) à partir des répliques.

Règles suivies (usage courant du sous-titrage) : 2 lignes maximum de 42 caractères,
7 secondes maximum, au moins 1 seconde, coupure de préférence après une ponctuation,
et jamais deux intervenants dans le même sous-titre.
"""
from __future__ import annotations

from dataclasses import dataclass

from .model import Project, Turn, Word, format_time

MAX_LINE = 42
MAX_LINES = 2
MAX_DURATION = 7.0
MIN_DURATION = 1.0
GAP_NEW_CUE = 1.2
PUNCTUATION = (".", "?", "!", "…", ",", ";", ":")


@dataclass
class Cue:
    start: float
    end: float
    lines: list[str]


def turn_words(turn: Turn) -> list[Word]:
    """Mots horodatés d'une réplique. Si le texte a été corrigé, les mots corrigés sont
    répartis sur la durée de la réplique, proportionnellement à leur longueur."""
    if turn.words_match_text():
        return [Word(w.start, w.end, w.text.strip()) for w in turn.words if w.text.strip()]
    tokens = turn.text.split()
    if not tokens:
        return []
    total = sum(len(t) + 1 for t in tokens)
    duration = max(turn.end - turn.start, 0.1)
    words, cursor = [], turn.start
    for token in tokens:
        length = duration * (len(token) + 1) / total
        words.append(Word(cursor, cursor + length, token))
        cursor += length
    return words


def wrap(text: str, width: int = MAX_LINE) -> list[str]:
    """Répartit le texte sur des lignes d'au plus `width` caractères, équilibrées sur 2 lignes."""
    words = text.split()
    if len(text) <= width or len(words) < 2:
        return [text]
    best, best_score = None, None
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        if len(a) > width or len(b) > width:
            continue
        score = abs(len(a) - len(b)) - (6 if a.endswith(PUNCTUATION) else 0)
        if best_score is None or score < best_score:
            best, best_score = [a, b], score
    if best:
        return best
    lines, line = [], ""
    for w in words:
        if line and len(line) + 1 + len(w) > width:
            lines.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    lines.append(line)
    return lines


def build_cues(project: Project, speaker_names: bool = False) -> list[Cue]:
    cues: list[Cue] = []
    capacity = MAX_LINE * MAX_LINES
    for turn in project.turns:
        words = turn_words(turn)
        prefix = f"{project.speaker_name(turn.speaker)} : " if speaker_names else ""
        group: list[Word] = []

        def flush():
            if not group:
                return
            text = prefix + " ".join(w.text for w in group)
            cues.append(Cue(group[0].start, group[-1].end, wrap(text)))
            group.clear()

        for w in words:
            if group:
                text_len = len(prefix) + len(" ".join(x.text for x in group)) + 1 + len(w.text)
                too_long = text_len > capacity - 2
                too_slow = w.end - group[0].start > MAX_DURATION
                pause = w.start - group[-1].end > GAP_NEW_CUE
                nice_break = group[-1].text.endswith(PUNCTUATION[:4]) and (group[-1].end - group[0].start) > 2.5
                if too_long or too_slow or pause or nice_break:
                    flush()
            group.append(w)
        flush()
    _fix_timing(cues)
    return cues


def _fix_timing(cues: list[Cue]) -> None:
    for i, cue in enumerate(cues):
        next_start = cues[i + 1].start if i + 1 < len(cues) else None
        if cue.end - cue.start < MIN_DURATION:
            cue.end = cue.start + MIN_DURATION
        if next_start is not None and cue.end > next_start - 0.04:
            cue.end = max(cue.start + 0.3, next_start - 0.04)


def to_srt(cues: list[Cue]) -> str:
    blocks = []
    for i, c in enumerate(cues, 1):
        blocks.append(f"{i}\n{format_time(c.start, True, ',')} --> {format_time(c.end, True, ',')}\n" + "\n".join(c.lines))
    return "\n\n".join(blocks) + "\n"


def to_vtt(cues: list[Cue]) -> str:
    blocks = ["WEBVTT"]
    for c in cues:
        blocks.append(f"{format_time(c.start, True)} --> {format_time(c.end, True)}\n" + "\n".join(c.lines))
    return "\n\n".join(blocks) + "\n"
