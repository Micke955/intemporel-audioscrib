import json

import pytest

from verbatim.align import SpeakerSegment, build_turns, number_speakers, speaker_for
from verbatim.exporters import export_docx, export_srt, export_txt, export_vtt
from verbatim.model import Project, Turn, Word, format_time
from verbatim.subtitles import MAX_LINE, build_cues, to_srt, to_vtt, wrap


def words_from(text, start=0.0, step=0.4):
    out, t = [], start
    for w in text.split():
        out.append(Word(t, t + step * 0.8, " " + w))
        t += step
    return out


def sample_project():
    a = words_from("Bonjour, merci d'avoir accepté cet entretien.", 0.0)
    b = words_from("Avec plaisir, c'est un sujet qui me tient à cœur.", 4.0)
    c = words_from("Pouvez-vous vous présenter ?", 9.0)
    segs = [SpeakerSegment(0, 3.5, "spk0"), SpeakerSegment(3.8, 8.5, "spk1"), SpeakerSegment(8.8, 11, "spk0")]
    turns = build_turns(a + b + c, segs)
    number_speakers(turns)
    p = Project(audio_path="entretien.mp3", turns=turns, duration=12)
    p.speakers = {s: f"Intervenant {s[1:]}" for s in p.speaker_ids()}
    return p


def test_turns_follow_speakers():
    p = sample_project()
    assert [t.speaker for t in p.turns] == ["S1", "S2", "S1"]
    assert p.turns[0].text == "Bonjour, merci d'avoir accepté cet entretien."
    assert p.turns[1].start == pytest.approx(4.0)
    assert all(t.words_match_text() for t in p.turns)


def test_isolated_word_is_smoothed():
    w = words_from("un deux trois quatre cinq six")
    segs = [SpeakerSegment(0, 0.7, "a"), SpeakerSegment(0.75, 1.1, "b"), SpeakerSegment(1.1, 3, "a")]
    turns = build_turns(w, segs)
    assert len(turns) == 1 and turns[0].speaker == "a"


def test_word_without_overlap_takes_nearest():
    assert speaker_for(10, 10.2, [SpeakerSegment(0, 2, "a"), SpeakerSegment(9, 9.9, "b")]) == "b"
    assert speaker_for(1, 2, []) is None


def test_long_pause_starts_new_turn():
    w = words_from("Oui.") + words_from("Et ensuite ?", start=10)
    turns = build_turns(w, [SpeakerSegment(0, 20, "a")])
    assert len(turns) == 2


def test_split_and_merge_keep_words():
    p = sample_project()
    t = p.turns[1]
    pos = t.text.index("c'est")
    new = p.split_turn(1, pos)
    assert new == 2 and p.turns[1].text == "Avec plaisir," and p.turns[2].text.startswith("c'est")
    assert p.turns[2].start == pytest.approx(p.turns[2].words[0].start)
    assert p.turns[1].words_match_text() and p.turns[2].words_match_text()
    p.merge_with_next(1)
    assert p.turns[1].text == "Avec plaisir, c'est un sujet qui me tient à cœur."
    assert p.turns[1].words_match_text()


def test_split_after_edit_estimates_time():
    p = sample_project()
    p.turns[1].text = "Avec grand plaisir, c'est un sujet important."
    assert not p.turns[1].words_match_text()
    p.split_turn(1, p.turns[1].text.index("c'est"))
    assert p.turns[1].start < p.turns[2].start < p.turns[2].end


def test_save_and_load_roundtrip(tmp_path):
    p = sample_project()
    p.audio_path = str(tmp_path / "audio" / "entretien.mp3")
    p.rename_speaker("S1", "Marie")
    path = tmp_path / "entretien.scrib"
    p.save(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["audio"] == "audio/entretien.mp3" or data["audio"] == "audio\\entretien.mp3"
    q = Project.load(path)
    assert q.speaker_name("S1") == "Marie" and q.turns[2].text == p.turns[2].text
    assert q.audio_path.endswith("entretien.mp3") and q.turns[0].words[0].text == p.turns[0].words[0].text


def test_load_rejects_other_json(tmp_path):
    path = tmp_path / "x.scrib"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        Project.load(path)


def test_turn_at():
    p = sample_project()
    assert p.turn_at(0.1) == 0 and p.turn_at(5) == 1 and p.turn_at(30) == 2


def test_format_time():
    assert format_time(3725.5) == "01:02:05"
    assert format_time(3725.5, True, ",") == "01:02:05,500"


def test_wrap_balanced():
    lines = wrap("Je pense que ce projet a vraiment changé la vie du quartier entier, honnêtement.")
    assert len(lines) == 2 and all(len(l) <= MAX_LINE for l in lines)


def test_cues_rules():
    long = " ".join(["mot"] * 120)
    p = Project(turns=[Turn("S1", 0, 60, long, words_from(long, 0, 0.5)), Turn("S2", 61, 63, "Oui tout à fait.", [])])
    cues = build_cues(p)
    for c in cues:
        assert len(c.lines) <= 2 and all(len(l) <= MAX_LINE for l in c.lines)
        assert c.end - c.start <= 7.0 + 1e-6
        assert c.end > c.start
    for a, b in zip(cues, cues[1:]):
        assert a.end <= b.start
    # pas de mélange d'intervenants : le dernier sous-titre est la réplique de S2 seule
    assert " ".join(cues[-1].lines) == "Oui tout à fait."


def test_srt_vtt_format():
    p = sample_project()
    p.rename_speaker("S1", "Marie")
    srt = to_srt(build_cues(p))
    assert srt.startswith("1\n00:00:00,000 --> ")
    vtt = to_vtt(build_cues(p, speaker_names=True))
    assert vtt.startswith("WEBVTT\n\n00:00:00.000 --> ") and "Marie : Bonjour" in vtt


def test_exports(tmp_path):
    p = sample_project()
    p.rename_speaker("S2", "Paul")
    export_txt(p, tmp_path / "a.txt")
    export_srt(p, tmp_path / "a.srt")
    export_vtt(p, tmp_path / "a.vtt")
    export_docx(p, tmp_path / "a.docx")
    txt = (tmp_path / "a.txt").read_text(encoding="utf-8-sig")
    assert "[00:00:04] Paul : Avec plaisir" in txt
    from docx import Document

    doc = Document(str(tmp_path / "a.docx"))
    body = "\n".join(par.text for par in doc.paragraphs)
    assert "Paul : Avec plaisir" in body and "Intervenant 1 : Bonjour" in body


def test_subwords_are_glued():
    from verbatim.align import merge_subwords

    raw = [Word(0, .2, " Alors"), Word(.25, .3, " j"), Word(.3, .6, "'étais"), Word(.7, .9, " chez"),
           Word(.95, 1.2, " ma"), Word(1.25, 1.5, " grand"), Word(1.5, 1.8, "-mère."), Word(2, 2.3, " Où"),
           Word(2.3, 2.4, " es"), Word(2.4, 2.6, "-tu"), Word(2.6, 2.7, " ?")]
    turns = build_turns(raw, [SpeakerSegment(0, .45, "a"), SpeakerSegment(.45, 3, "b")])
    text = " ".join(t.text for t in turns)
    assert "j'étais" in text and "grand-mère." in text and "es-tu" in text
    # le mot « j'étais » n'est pas coupé entre deux intervenants
    assert all("'étais" not in t.text or "j'étais" in t.text for t in turns)
    assert all(t.words_match_text() for t in turns)
    assert len(merge_subwords(raw)) == 8


def test_effacer_ne_traverse_pas_les_liens(tmp_path):
    import os

    from verbatim.musique_ia import _effacer

    cible = tmp_path / "vrai"
    cible.mkdir()
    (cible / "python.exe").write_text("x")
    d = tmp_path / "python"
    d.mkdir()
    (d / "autre.txt").write_text("y")
    os.symlink(cible, d / "cpython-3.11", target_is_directory=True)
    _effacer(d)
    assert not d.exists()
    assert (cible / "python.exe").exists()   # on retire le lien, jamais ce vers quoi il pointe


def test_musique_erreur_carte_graphique_reconnue():
    from verbatim.musique_ia import _erreur_carte

    assert _erreur_carte({"erreur": "RuntimeError: CUDA error: an illegal instruction was encountered", "code": 1})
    assert _erreur_carte({"code": 3221225477})                    # plantage sans message
    assert not _erreur_carte({"erreur": "Accès refusé par Hugging Face", "code": 1})
    assert not _erreur_carte({"fini": "x.wav", "code": 0})


def test_musique_carte_ancienne_jamais_utilisee(monkeypatch):
    import verbatim.musique_ia as mi
    import verbatim.engine as eng

    monkeypatch.setattr(eng, "_cuda_available", lambda: True)
    monkeypatch.setattr(mi, "capacite_gpu", lambda: 5.0)      # GTX 960M
    assert mi._gpu() is False and mi.modele_conseille() == "small-music"
    monkeypatch.setattr(mi, "capacite_gpu", lambda: None)     # inconnue : processeur
    assert mi._gpu() is False
    monkeypatch.setattr(mi, "capacite_gpu", lambda: 8.6)
    assert mi._gpu() is True


def test_musique_installation_hors_dossier_interdite():
    import verbatim.musique_ia as mi

    env = mi._env(hors_ligne=True)
    assert env["UV_PYTHON_INSTALL_BIN"] == "0" and env["UV_PYTHON_INSTALL_REGISTRY"] == "0"
