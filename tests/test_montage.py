import numpy as np
import pytest

from verbatim import montage as M
from verbatim.model import Project, Turn


def projet():
    p = Project()
    p.duration = 20.0
    # A pose les questions, B répond
    p.turns = [Turn("A", 0.0, 2.0, "Question ?"), Turn("B", 2.5, 8.0, "Réponse."),
               Turn("A", 9.0, 10.0, "Et après ?"), Turn("B", 10.5, 18.0, "Suite.")]
    return p


def test_couper_retire_les_questions_et_le_silence_qui_suit():
    p = projet()
    m = M.Montage(actions={"A": M.COUPER})
    pl = M.plan(p.turns, m, 20.0)
    assert pl.coupes == [(0.0, 2.5), (9.0, 10.5)]
    assert pl.duree == pytest.approx(16.0)
    # la réponse de B commence tout de suite
    assert pl.vers_montage(2.5) == pytest.approx(0.0)
    assert pl.vers_montage(10.5) == pytest.approx(6.5)
    assert pl.vers_source(6.5) == pytest.approx(10.5)
    assert pl.parole == [(0.0, 5.5), (6.5, 14.0)]


def test_rendre_muet_garde_la_duree():
    p = projet()
    pl = M.plan(p.turns, M.Montage(actions={"A": M.MUET}), 20.0)
    assert pl.coupes == [] and pl.duree == pytest.approx(20.0)
    assert pl.muets == [(0.0, 2.0), (9.0, 10.0)]
    assert pl.parole == [(2.5, 8.0), (10.5, 18.0)]


def test_sauvegarde_dans_la_seance():
    m = M.Montage(actions={"A": M.MUET, "B": M.GARDER})
    piste = M.Piste(nom="Piano")
    piste.clips.append(M.Clip("musique.mp3", debut=3.0, boucle=True))
    m.pistes.append(piste)
    p = projet()
    p.montage = m.to_dict()
    q = Project.from_dict(p.to_dict())
    m2 = M.Montage.from_dict(q.montage)
    assert m2.actions == {"A": M.MUET}
    assert m2.pistes[0].nom == "Piano" and m2.pistes[0].clips[0].boucle and m2.pistes[0].clips[0].debut == 3.0


def test_longueur_des_clips():
    c = M.Clip("x", debut=5, entree=2)
    assert M.longueur(c, 10, 60) == 8          # jusqu'à la fin du fichier
    c.boucle = True
    assert M.longueur(c, 10, 60) == 55         # jusqu'à la fin du montage
    c.duree = 20
    assert M.longueur(c, 10, 60) == 20         # boucle sur une durée choisie
    c.boucle = False
    assert M.longueur(c, 10, 60) == 8          # sans boucle : pas plus que le fichier


def test_baisse_sous_la_voix():
    t = np.array([0.0, 1.9, 2.5, 5.0, 8.0, 9.5])
    g = M.baisse_gain(t, [(2.5, 8.0)], 12.0)
    assert g[0] == pytest.approx(1.0)
    assert g[2] == pytest.approx(M.db(-12)) and g[3] == pytest.approx(M.db(-12))
    assert g[1] > g[2] and g[5] == pytest.approx(1.0)


def _rendu(tmp_path, monkeypatch, m, musique=None):
    sr = M.SR
    voix = np.zeros(int(20 * sr), np.float32)
    voix[: int(2 * sr)] = 0.5                       # A (0-2 s)
    voix[int(2.5 * sr): int(8 * sr)] = 0.25        # B
    voix[int(9 * sr): int(10 * sr)] = 0.5          # A
    voix[int(10.5 * sr): int(18 * sr)] = 0.25      # B

    def fake_iter(path, sr_, *a, **k):
        for i in range(0, len(voix), 7 * sr):
            yield voix[i: i + 7 * sr]

    import verbatim.nettoyage.flux as flux
    monkeypatch.setattr(flux, "iter_audio", fake_iter)
    monkeypatch.setattr(flux, "probe_duration", lambda p: 20.0)
    out = tmp_path / "montage.wav"
    sons = {"musique.wav": musique} if musique is not None else {}
    M.rendre(projet(), m, "voix.wav", out, sons=sons)
    data = np.frombuffer(out.read_bytes()[44:], "<i2").reshape(-1, 2).astype(np.float32) / 32767
    return data


def test_rendu_coupe_l_intervieweuse(tmp_path, monkeypatch):
    out = _rendu(tmp_path, monkeypatch, M.Montage(actions={"A": M.COUPER}))
    sr = M.SR
    assert len(out) / sr == pytest.approx(16.0, abs=0.01)
    assert np.abs(out[: int(5.4 * sr)]).max() == pytest.approx(0.25, abs=0.01)   # seulement B
    assert np.abs(out).max() < 0.3                                               # plus jamais A


def test_rendu_musique_en_boucle_baissee_sous_la_voix(tmp_path, monkeypatch):
    sr = M.SR
    musique = np.full((sr, 2), 16384, np.int16)        # 1 s, 0,5 d'amplitude
    piste = M.Piste(nom="Fond", volume_db=0.0, baisse=True, baisse_db=20.0)
    piste.clips.append(M.Clip("musique.wav", debut=0.0, boucle=True, fondu_entree=0, fondu_sortie=0))
    m = M.Montage(actions={"A": M.MUET}, pistes=[piste])
    out = _rendu(tmp_path, monkeypatch, m, musique)
    assert len(out) / sr == pytest.approx(20.0, abs=0.01)
    seul = out[int(0.5 * sr), 0]        # A est muette : musique pleine
    sous_voix = out[int(5 * sr), 0] - 0.25
    assert seul == pytest.approx(0.5, abs=0.02)
    assert sous_voix == pytest.approx(0.05, abs=0.01)   # -20 dB pendant que B parle
    assert np.abs(out).max() <= 1.0
