import numpy as np

from verbatim.model import Word
from verbatim.phrases import phrases, reattribuer

VA, VB = np.eye(4)[0], np.eye(4)[1]


def make(text_spk, step=0.4):
    out, t = [], 0.0
    for text, spk in text_spk:
        for w in text.split():
            out.append((Word(t, t + step - 0.05, " " + w), spk))
            t += step
        t += 0.2
    return out


def truth_embed(truth):
    # empreinte « idéale » : la voix majoritaire réellement présente sur [a, b]
    def embed(a, b):
        votes = {}
        for s, e, spk in truth:
            ov = min(b, e) - max(a, s)
            if ov > 0:
                votes[spk] = votes.get(spk, 0) + ov
        if not votes:
            return None
        return VA if max(votes, key=votes.get) == "A" else VB
    return embed


def test_decoupe_en_phrases():
    lab = make([("Comment vas-tu aujourd'hui ?", "a"), ("Très bien merci.", "b")])
    assert phrases(lab) == [(0, 4), (4, 7)]


def test_phrase_mal_coupee_remise_en_bloc():
    # la séparation d'origine donne « Ma famille, elle était » à la question
    lab = make([("Comment décrirais-tu ta famille en quelques mots ?", "a"), ("Ma famille, elle était", "a"),
                ("traditionnelle. Mes parents étaient des gens honnêtes et travailleurs.", "b"),
                ("Ils travaillaient tous les deux à la ferme du village depuis toujours.", "b"),
                ("Et toi, tu aidais souvent tes parents à la ferme le dimanche ?", "a")])
    # vérité : la réponse commence à « Ma »
    t_ma = lab[8][0].start
    truth = [(0, t_ma - 0.01, "A"), (t_ma, lab[-12][0].end + 0.01, "B"), (lab[-11][0].start, 99, "A")]
    new, n = reattribuer(lab, truth_embed(truth), {"a": VA, "b": VB})
    assert n >= 1
    assert [s for _, s in new[8:13]] == ["b"] * 5            # « Ma famille, elle était traditionnelle. »
    assert all(s == "a" for _, s in new[:8])


def test_phrase_courte_garde_l_attribution_d_origine():
    lab = make([("Oui.", "b")])
    new, n = reattribuer(lab, lambda a, b: VA, {"a": VA, "b": VB})
    assert n == 0 and new[0][1] == "b"
