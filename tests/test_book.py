import numpy as np
import pytest
from docx import Document

from verbatim.audio_tools import enhance, peaks
from verbatim.book import Session, export_manuscript, export_quotes, export_themes, guess_narrators
from verbatim.cleaning import clean_spoken
from verbatim.library import Library, fold
from verbatim.model import Project, Turn


def project(title, turns, path=None):
    p = Project(audio_path="a.m4a", title=title, turns=turns, duration=100)
    p.speakers = {"S1": "Léa", "S2": "Monique"}
    return p


def sample_sessions(tmp_path):
    p1 = project("Séance 1", [
        Turn("S1", 0, 3, "Où es-tu née ?"),
        Turn("S2", 4, 10, "Euh, à Chartres, euh, le 3 juin 61.", tags=["Enfance"]),
        Turn("S2", 11, 20, "La maison était grande, il y avait un étage.", tags=["Maison", "Enfance"], star=True),
        Turn("S1", 21, 22, "D'accord."),
    ])
    p2 = project("Séance 2", [
        Turn("S1", 0, 3, "Comment était l'école ?"),
        Turn("S2", 4, 30, "J'étais timide et réservée, je je faisais pas trop d'efforts.", tags=["École"], note="vérifier le nom de la maîtresse"),
    ])
    out = []
    for i, p in enumerate((p1, p2), 1):
        path = tmp_path / f"s{i}.scrib"
        p.save(path)
        out.append(Session(str(path), p))
    return out


def test_cleaning():
    assert clean_spoken("Euh, à Chartres, euh, le 3 juin 61.") == "À Chartres, le 3 juin 61."
    assert clean_spoken("je je pense que oui") == "Je pense que oui"
    assert clean_spoken("nous nous sommes mariés") == "Nous nous sommes mariés"
    assert clean_spoken("hum. alors on y va") == "Alors on y va"
    assert clean_spoken("le jeudi il n'y avait pas d'école") == "Le jeudi il n'y avait pas d'école"


def test_library_persons_sessions_search(tmp_path):
    sessions = sample_sessions(tmp_path)
    lib = Library(tmp_path / "bibliotheque.json")
    monique = lib.add_person("Monique Dupont")
    for s in sessions:
        lib.add_session(monique.id, s.path)
    lib.move_session(monique.id, sessions[1].path, -1)
    again = Library(tmp_path / "bibliotheque.json")
    person = again.get(monique.id)
    assert person.initials() == "MD"
    assert [fold(p) for p in person.sessions] == [fold(str((tmp_path / "s2.scrib").resolve())), fold(str((tmp_path / "s1.scrib").resolve()))]
    assert again.person_of(sessions[0].path).id == monique.id
    hits = again.search("ecole")
    assert len(hits) == 1 and hits[0].session == "Séance 2" and hits[0].speaker == "Léa"
    hits = again.search("CHARTRES")
    assert hits and "Chartres" in hits[0].snippet
    again.remove_session(sessions[0].path)
    assert again.person_of(sessions[0].path) is None


def test_tags_survive_save_split_merge(tmp_path):
    p = project("x", [Turn("S2", 0, 10, "Un deux trois quatre.", tags=["Enfance"], star=True, note="n")])
    p.split_turn(0, 8)
    assert p.turns[1].tags == ["Enfance"] and p.turns[1].star
    p.merge_with_next(0)
    assert p.turns[0].tags == ["Enfance"] and p.turns[0].star
    path = tmp_path / "x.scrib"
    p.save(path)
    q = Project.load(path)
    assert q.turns[0].tags == ["Enfance"] and q.turns[0].star and q.turns[0].note == "n" and q.title == "x"


def body(path):
    return "\n".join(par.text for par in Document(str(path)).paragraphs)


def test_manuscript(tmp_path):
    sessions = sample_sessions(tmp_path)
    narrators = guess_narrators(sessions)
    assert narrators == {"Monique"}
    out = tmp_path / "manuscrit.docx"
    n = export_manuscript(sessions, out, "Monique", narrators, questions="titles", clean=True)
    text = body(out)
    assert "À Chartres, le 3 juin 61. La maison était grande" in text  # répliques jointes, nettoyées
    assert "Où es-tu née ?" in text and "D'accord" not in text and "00:00" not in text
    assert "Séance 1" in text and "Séance 2" in text and n == 2
    export_manuscript(sessions, out, "Monique", narrators, questions="remove", clean=False)
    text = body(out)
    assert "Où es-tu née" not in text and "Euh, à Chartres" in text


def test_themes_and_quotes(tmp_path):
    sessions = sample_sessions(tmp_path)
    out = tmp_path / "themes.docx"
    assert export_themes(sessions, out, "Monique") == 4
    text = body(out)
    assert text.index("Enfance") < text.index("La maison était grande") and "Séance 2 · 00:00:04 · Monique" in text
    assert "vérifier le nom de la maîtresse" in text
    out2 = tmp_path / "citations.docx"
    assert export_quotes(sessions, out2, "Monique") == 1
    assert "« La maison était grande" in body(out2)


def test_enhance_boosts_quiet_voice_and_reduces_hiss():
    sr = 16000
    t = np.arange(sr * 6) / sr
    rng = np.random.default_rng(0)
    voice = np.sin(2 * np.pi * 220 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 3 * t))
    voice[: sr * 3] *= 0.12          # 3 s de voix très faible, puis 3 s normale
    voice[int(sr * 2.5): int(sr * 3.0)] = 0  # un silence
    hiss = 0.003 * rng.normal(size=len(t))
    y = enhance((voice * 0.3 + hiss).astype(np.float32), sr)
    assert len(y) == len(t) and np.max(np.abs(y)) <= 0.9
    quiet_before = np.sqrt(np.mean((voice[: sr * 2] * 0.3) ** 2))
    quiet_after = np.sqrt(np.mean(y[: sr * 2] ** 2))
    assert quiet_after > 3 * quiet_before                     # la voix faible est remontée
    silence = slice(int(sr * 2.6), int(sr * 2.9))
    assert np.sqrt(np.mean(y[silence] ** 2)) < 0.5 * quiet_after  # le souffle reste bas


def test_peaks():
    x = np.concatenate([np.zeros(1000), np.ones(1000) * 0.5]).astype(np.float32)
    p = peaks(x, 10)
    assert len(p) == 10 and p[0] == 0 and p[-1] == pytest.approx(1.0)
