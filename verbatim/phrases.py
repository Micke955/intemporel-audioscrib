"""Attribution des phrases aux intervenants.

La séparation des voix travaille sur des tranches de son, sans connaître le texte : ses
changements de personne tombent souvent une demi-seconde trop tôt ou trop tard, ou au
milieu d'une phrase. Ici, on reprend chaque phrase entière (repérée grâce à la ponctuation
et aux silences de la transcription), on mesure son empreinte vocale et on la compare à
celle de chaque intervenant. Une phrase claire est attribuée en bloc à la voix la plus
proche ; une phrase trop courte ou ambiguë garde l'attribution d'origine."""
from __future__ import annotations

from collections import defaultdict
from typing import Callable

import numpy as np

SENTENCE_END = (".", "?", "!", "…")
PAUSE = 0.6            # un silence de 0,6 s termine une phrase (texte sans ponctuation)
MAX_PHRASE = 12.0      # au-delà, on coupe aux virgules ou aux silences plus courts
MIN_EMBED = 1.0        # en dessous d'une seconde de voix, l'empreinte n'est pas fiable
MARGE_CHANGE = 0.06    # écart de ressemblance demandé pour contredire la séparation d'origine
MARGE_MIXTE = 0.03     # pour trancher une phrase coupée en deux par la séparation d'origine


def phrases(labelled) -> list[tuple[int, int]]:
    """Découpe les mots en phrases : [(début, fin exclue), …]."""
    out = []
    start = 0
    n = len(labelled)
    for i in range(n):
        w = labelled[i][0]
        end = i == n - 1
        gap = labelled[i + 1][0].start - w.end if not end else 0.0
        long_ = w.end - labelled[start][0].start
        text = w.text.strip()
        cut = (end or text.endswith(SENTENCE_END) or gap >= PAUSE
               or (long_ > MAX_PHRASE and (text.endswith((",", ";", ":")) or gap >= 0.25)))
        if cut:
            out.append((start, i + 1))
            start = i + 1
    return out


def centroides(labelled, embed: Callable[[float, float], np.ndarray | None], max_par_voix: int = 10) -> dict:
    """Empreinte de chaque intervenant : moyenne de ses plus longs passages sans changement
    de voix (bords exclus, souvent mal attribués)."""
    runs = defaultdict(list)
    i, n = 0, len(labelled)
    while i < n:
        j = i
        while j + 1 < n and labelled[j + 1][1] == labelled[i][1]:
            j += 1
        if j - i >= 4:
            a, b = labelled[i + 1][0].start, labelled[j - 1][0].end
            if b - a >= 2.0:
                runs[labelled[i][1]].append((a, b))
        i = j + 1
    out = {}
    for spk, spans in runs.items():
        vecs = [v for v in (embed(a, b) for a, b in sorted(spans, key=lambda s: s[0] - s[1])[:max_par_voix]) if v is not None]
        if vecs:
            c = np.mean(vecs, axis=0)
            out[spk] = c / (np.linalg.norm(c) + 1e-9)
    return out


def reattribuer(labelled, embed: Callable[[float, float], np.ndarray | None], cents: dict | None = None):
    """Renvoie (nouvelle attribution, nombre de phrases changées)."""
    if cents is None:
        cents = centroides(labelled, embed)
    if len(cents) < 2:
        return labelled, 0
    speakers = list(cents)
    mat = np.vstack([cents[s] for s in speakers])
    result = list(labelled)
    changed = 0
    for lo, hi in phrases(labelled):
        votes: dict[str, float] = defaultdict(float)
        for w, s in labelled[lo:hi]:
            votes[s] += max(0.05, w.end - w.start)
        current = max(votes, key=votes.get)
        mixte = len(votes) > 1
        a, b = labelled[lo][0].start, labelled[hi - 1][0].end
        if b - a < MIN_EMBED or current not in cents:
            continue
        v = embed(a, b)
        if v is None:
            continue
        sims = mat @ v
        best = speakers[int(np.argmax(sims))]
        cur_sim = float(sims[speakers.index(current)])
        gain = float(sims.max()) - cur_sim
        if mixte:
            # phrase coupée par la séparation d'origine : en bloc si une voix l'emporte nettement
            others = [s for s in votes if s != best and s in cents]
            margin = float(sims.max()) - max((float(sims[speakers.index(s)]) for s in others), default=-1.0)
            if margin >= MARGE_MIXTE:
                if any(s != best for _, s in labelled[lo:hi]):
                    changed += 1
                for k in range(lo, hi):
                    result[k] = (labelled[k][0], best)
        elif best != current and gain >= MARGE_CHANGE:
            changed += 1
            for k in range(lo, hi):
                result[k] = (labelled[k][0], best)
    return result, changed
