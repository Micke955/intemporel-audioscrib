from verbatim.align import boundary_hypotheses, label_words, SpeakerSegment
from verbatim.model import Project, Turn, Word


def words(text, start=0.0, step=0.3):
    out = []
    t = start
    for w in text.split():
        out.append(Word(t, t + step - 0.05, " " + w))
        t += step
    return out


def test_hypothese_fin_de_phrase_mal_placee():
    # « ... quelques mots ? Ma famille, elle était | traditionnelle. » : la voix change trop tard
    w = words("Comment décrirais-tu ta famille en quelques mots ? Ma famille, elle était traditionnelle. Mes parents étaient honnêtes.")
    change = 12  # index de « traditionnelle. »
    segs = [SpeakerSegment(0, w[change].start - 0.01, "a"), SpeakerSegment(w[change].start - 0.01, 99, "b")]
    labelled = label_words(w, segs)
    hyps = boundary_hypotheses(labelled)
    assert len(hyps) == 1
    h = hyps[0]
    lo, hi = h["fin_a"]
    assert [x[0].text.strip() for x in labelled[lo:hi]] == ["Ma", "famille,", "elle", "était"]
    lo, hi = h["debut_b"]
    assert [x[0].text.strip() for x in labelled[lo:hi]] == ["traditionnelle."]


def test_pas_d_hypothese_quand_le_changement_tombe_sur_une_fin_de_phrase():
    w = words("Tu viens ? Oui je viens.")
    segs = [SpeakerSegment(0, w[2].end + 0.01, "a"), SpeakerSegment(w[2].end + 0.01, 99, "b")]
    assert boundary_hypotheses(label_words(w, segs)) == []


def projet():
    return Project(turns=[
        Turn("a", 0, 5, "Comment décrirais-tu ta famille ? Ma famille, elle était", []),
        Turn("b", 5, 9, "traditionnelle. Mes parents étaient honnêtes.", []),
    ])


def test_deplacer_la_fin_vers_la_reponse():
    p = projet()
    pos = p.turns[0].text.index("Ma famille")
    p.move_tail_to_next(0, pos)
    assert p.turns[0].text == "Comment décrirais-tu ta famille ?"
    assert p.turns[1].text.startswith("Ma famille, elle était traditionnelle.") and p.turns[1].speaker == "b"
    assert len(p.turns) == 2


def test_deplacer_le_debut_vers_la_question():
    p = projet()
    pos = p.turns[1].text.index("Mes parents")
    p.move_head_to_prev(1, pos)
    assert p.turns[0].text.endswith("elle était traditionnelle.") and p.turns[0].speaker == "a"
    assert p.turns[1].text == "Mes parents étaient honnêtes." and p.turns[1].speaker == "b"


def test_correction_garde_les_mots_alignes():
    from verbatim.model import mots_douteux

    t = Turn("a", 0, 3, "Ma famille était traditionelle", [
        Word(0, .5, " Ma"), Word(.5, 1, " famille"), Word(1, 1.5, " était"), Word(1.5, 3, " traditionelle", 0.3)])
    assert [w.text.strip() for _, _, w in mots_douteux(t)] == ["traditionelle"]
    t.set_text("Ma famille, elle était traditionnelle")
    assert t.words_match_text()
    assert [w.text.strip() for w in t.words] == ["Ma", "famille,", "elle", "était", "traditionnelle"]
    assert mots_douteux(t) == []                       # le mot corrigé est vérifié
    assert t.words[3].start == 1.0                     # « était » garde son heure
    assert 0.5 <= t.words[2].start <= t.words[2].end <= 1.0


def test_annuler_retablir():
    from verbatim.model import Historique

    p = projet()
    h = Historique(p)
    h.photo("couper")
    p.split_turn(0, p.turns[0].text.index("Ma famille"))
    assert len(p.turns) == 3
    h.photo("intervenant")
    p.turns[1].speaker = "b"
    assert h.annuler() == "intervenant" and p.turns[1].speaker == "a"
    assert h.annuler() == "couper" and len(p.turns) == 2
    assert h.annuler() is None
    assert h.retablir() == "couper" and len(p.turns) == 3
    h.photo("autre")
    assert h.prochain_retablir is None


def test_phrase_en_tete_de_reponse_verifiee_seulement_sur_demande():
    # « … mon réservoir. | Rien à voir avec aujourd'hui. Quel souvenir gardes-tu ? » :
    # la voix change sur une fin de phrase, mais la première phrase peut encore être à A
    w = words("Je remplissais mon réservoir. Rien à voir avec aujourd'hui. Quel souvenir gardes-tu ?")
    change = 4
    segs = [SpeakerSegment(0, w[change].start - 0.01, "a"), SpeakerSegment(w[change].start - 0.01, 99, "b")]
    labelled = label_words(w, segs)
    assert boundary_hypotheses(labelled) == []
    hyps = boundary_hypotheses(labelled, tetes=True)
    assert len(hyps) == 1 and hyps[0]["net"]
    lo, hi = hyps[0]["debut_b"]
    assert [x[0].text.strip() for x in labelled[lo:hi]] == ["Rien", "à", "voir", "avec", "aujourd'hui."]
    assert hyps[0]["fin_a"] is None  # A n'a qu'une phrase : jamais déplacée en entier


def test_reponse_d_une_seule_phrase_jamais_deplacee():
    w = words("Tu viens ? Oui je viens.")
    segs = [SpeakerSegment(0, w[2].end + 0.01, "a"), SpeakerSegment(w[2].end + 0.01, 99, "b")]
    assert boundary_hypotheses(label_words(w, segs), tetes=True) == []
