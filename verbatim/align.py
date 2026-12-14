"""Réunit la transcription (mots horodatés) et la séparation des intervenants (qui parle quand)."""
from __future__ import annotations

from dataclasses import dataclass

from .model import Turn, Word, join_text

# Au-delà de ce silence, on commence une nouvelle réplique même si c'est le même intervenant.
PAUSE_NEW_TURN = 4.0
# Une réplique très longue est coupée à la fin d'une phrase au-delà de cette durée.
MAX_TURN_SECONDS = 90.0
SENTENCE_END = (".", "?", "!", "…")


@dataclass
class SpeakerSegment:
    start: float
    end: float
    speaker: str


def speaker_for(start: float, end: float, segments: list[SpeakerSegment]) -> str | None:
    """Intervenant qui recouvre le plus l'intervalle ; à défaut, le segment le plus proche."""
    if not segments:
        return None
    best, best_overlap = None, 0.0
    for seg in segments:
        overlap = min(end, seg.end) - max(start, seg.start)
        if overlap > best_overlap:
            best, best_overlap = seg.speaker, overlap
    if best is not None:
        return best
    middle = (start + end) / 2
    nearest = min(segments, key=lambda s: 0.0 if s.start <= middle <= s.end else min(abs(s.start - middle), abs(s.end - middle)))
    return nearest.speaker


def merge_subwords(words: list[Word]) -> list[Word]:
    """Whisper découpe certains mots en morceaux (« j » + « 'étais », « grand » + « -mère »).
    Un morceau sans espace devant est recollé au mot précédent : le texte reste correct
    (« j'étais ») et un mot n'est jamais partagé entre deux répliques."""
    merged: list[Word] = []
    for w in words:
        if not w.text.strip():
            continue
        prev = merged[-1] if merged else None
        attached = (
            prev is not None
            and not w.text[:1].isspace()
            and w.start - prev.end < 0.5
            and not prev.text.rstrip().endswith((".", "?", "!", "…", ","))
        )
        if attached:
            merged[-1] = Word(prev.start, max(prev.end, w.end), prev.text + w.text, min(prev.prob, w.prob))
        else:
            merged.append(Word(w.start, w.end, w.text if w.text[:1].isspace() else " " + w.text, w.prob))
    return merged


def label_words(words: list[Word], segments: list[SpeakerSegment], default_speaker: str = "S1") -> list[tuple[Word, str]]:
    """Attribue un intervenant à chaque mot (d'après la séparation des voix)."""
    words = merge_subwords(words)
    labelled = [(w, speaker_for(w.start, w.end, segments) or default_speaker) for w in words if w.text.strip()]
    return _smooth(labelled)


def group_turns(labelled: list[tuple[Word, str]]) -> list[Turn]:
    """Regroupe les mots consécutifs d'un même intervenant en répliques."""
    turns: list[Turn] = []
    for word, speaker in labelled:
        current = turns[-1] if turns else None
        new_turn = (
            current is None
            or current.speaker != speaker
            or word.start - current.end > PAUSE_NEW_TURN
            or (current.end - current.start > MAX_TURN_SECONDS and current.text.rstrip().endswith(SENTENCE_END))
        )
        if new_turn:
            turns.append(Turn(speaker, word.start, word.end, word.text.strip(), [word]))
        else:
            current.text = join_text(current.text, word.text.strip())
            current.end = max(current.end, word.end)
            current.words.append(word)
    return turns


def build_turns(words: list[Word], segments: list[SpeakerSegment], default_speaker: str = "S1") -> list[Turn]:
    """Attribue un intervenant à chaque mot puis regroupe les mots consécutifs en répliques."""
    return group_turns(label_words(words, segments, default_speaker))


# ---------------------------------------------------------------- frontières entre intervenants

BOUNDARY_WORDS = 10      # on cherche la fin de phrase la plus proche à 10 mots au plus…
BOUNDARY_SECONDS = 4.0   # … et 4 secondes au plus du changement de voix
BOUNDARY_PAUSE = 0.5     # un silence de 0,5 s compte comme une fin de phrase (texte sans ponctuation)


def _ends_sentence(labelled, i: int) -> bool:
    w = labelled[i][0]
    if w.text.strip().endswith(SENTENCE_END):
        return True
    return i + 1 < len(labelled) and labelled[i + 1][0].start - w.end >= BOUNDARY_PAUSE


def boundary_hypotheses(labelled: list[tuple[Word, str]], tetes: bool = False) -> list[dict]:
    """Changements de voix tombés au milieu d'une phrase. La séparation des voix est souvent
    en retard ou en avance d'une seconde : pour chacun, deux hypothèses à vérifier avec les
    empreintes vocales — la fin de la phrase précédente appartient en fait au nouvel
    intervenant (« ... quelques mots ? | Ma famille, elle était » -> « Ma famille, elle était »
    passe au suivant), ou le début de la réplique suivante appartient encore à l'ancien.

    Avec ``tetes``, les changements tombés sur une fin de phrase sont aussi vérifiés : une courte
    phrase en tête de réplique (« Rien à voir avec aujourd'hui. | Quel souvenir… ? ») ou en fin
    de réplique peut appartenir à l'autre voix. Ces hypothèses portent ``"net": True`` et
    demandent une ressemblance plus nette pour être retenues."""
    out = []
    n = len(labelled)
    for c in range(1, n):
        a_spk, b_spk = labelled[c - 1][1], labelled[c][1]
        if a_spk == b_spk:
            continue
        net = _ends_sentence(labelled, c - 1)
        if net and not tetes:
            continue
        hyp = {"change": c, "avant": a_spk, "apres": b_spk, "fin_a": None, "debut_b": None, "net": net}
        if net:
            # la dernière phrase de A (avant le changement) et la première de B
            k = c - 2
            while k >= 0 and c - 1 - k <= BOUNDARY_WORDS and labelled[c - 1][0].end - labelled[k][0].end <= BOUNDARY_SECONDS:
                if labelled[k][1] != a_spk:
                    break
                if _ends_sentence(labelled, k):
                    hyp["fin_a"] = (k + 1, c)
                    break
                k -= 1
            k = c
            while k < n and k - c < BOUNDARY_WORDS and labelled[k][0].end - labelled[c][0].start <= BOUNDARY_SECONDS:
                if labelled[k][1] != b_spk:
                    break
                if _ends_sentence(labelled, k):
                    if k + 1 < n and labelled[k + 1][1] == b_spk:  # il reste une suite à B
                        hyp["debut_b"] = (c, k + 1)
                    break
                k += 1
            if hyp["fin_a"] and hyp["fin_a"][0] - 1 >= 0 and labelled[hyp["fin_a"][0] - 1][1] != a_spk:
                hyp["fin_a"] = None  # A réduit à cette seule phrase : c'est une réplique entière
            if hyp["fin_a"] or hyp["debut_b"]:
                out.append(hyp)
            continue
        # fin de phrase précédente (dans la réplique de A) -> la queue [k+1, c) irait à B
        k = c - 2
        while k >= 0 and c - 1 - k <= BOUNDARY_WORDS and labelled[c - 1][0].end - labelled[k][0].end <= BOUNDARY_SECONDS:
            if labelled[k][1] != a_spk:
                break
            if _ends_sentence(labelled, k):
                hyp["fin_a"] = (k + 1, c)
                break
            k -= 1
        # fin de la phrase commencée par B -> la tête [c, k+1) irait à A
        k = c
        while k < n and k - c < BOUNDARY_WORDS and labelled[k][0].end - labelled[c][0].start <= BOUNDARY_SECONDS:
            if labelled[k][1] != b_spk:
                break
            if _ends_sentence(labelled, k):
                hyp["debut_b"] = (c, k + 1)
                break
            k += 1
        if hyp["fin_a"] or hyp["debut_b"]:
            out.append(hyp)
    return out


def _smooth(labelled: list[tuple[Word, str]]) -> list[tuple[Word, str]]:
    """Évite qu'un ou deux mots isolés changent d'intervenant au milieu d'une phrase
    (erreur fréquente aux frontières entre deux voix)."""
    result = list(labelled)
    n = len(result)
    i = 0
    while i < n:
        j = i
        while j + 1 < n and result[j + 1][1] == result[i][1]:
            j += 1
        run = j - i + 1
        prev_speaker = result[i - 1][1] if i > 0 else None
        next_speaker = result[j + 1][1] if j + 1 < n else None
        run_seconds = result[j][0].end - result[i][0].start
        if run <= 2 and run_seconds < 1.0 and prev_speaker is not None and prev_speaker == next_speaker:
            for k in range(i, j + 1):
                result[k] = (result[k][0], prev_speaker)
        i = j + 1
    return result


def number_speakers(turns: list[Turn]) -> dict[str, str]:
    """Renomme les identifiants techniques en S1, S2… dans l'ordre d'apparition."""
    mapping: dict[str, str] = {}
    for t in turns:
        if t.speaker not in mapping:
            mapping[t.speaker] = f"S{len(mapping) + 1}"
        t.speaker = mapping[t.speaker]
    return mapping
