"""Tests du nettoyage audio (logique en numpy ; les moteurs d'IA sont testés sous Windows)."""
import os
from pathlib import Path

import numpy as np
import pytest

from verbatim.nettoyage import flux
from verbatim.nettoyage.analyse import CATEGORIES, EV_HOP, Analyse
from verbatim.nettoyage.moteurs import SR, Classique
from verbatim.nettoyage.pipeline import (
    PRESETS, Reglages, choix_automatique, courbes, limiteur, mixer, parametres,
)


def test_fenetres_couvrent_tout_sans_trou():
    x = np.arange(10_000, dtype=np.float32)
    blocks = (x[i:i + 777] for i in range(0, len(x), 777))
    got = []
    for pos, seg, off, core in flux.windows(blocks, 1000, 150):
        assert seg[off] == pos
        got.append(seg[off:off + core])
        if pos > 0:
            assert off == 150
    assert np.array_equal(np.concatenate(got), x)


def test_wav_aller_retour(tmp_path):
    x = (np.sin(np.arange(4800) / 10) * 0.5).astype(np.float32)
    path = tmp_path / "a.wav"
    flux.write_wav(path, x, 48000)
    y, sr = flux.read_wav(path)
    assert sr == 48000 and len(y) == len(x) and np.max(np.abs(y - x)) < 1e-3


def test_wav_flottant(tmp_path):
    import struct

    x = np.linspace(-0.5, 0.5, 100, dtype=np.float32)
    data = x.astype("<f4").tobytes()
    head = (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE" + b"fmt " +
            struct.pack("<IHHIIHH", 16, 3, 1, 48000, 48000 * 4, 4, 32) + b"data" + struct.pack("<I", len(data)))
    (tmp_path / "f.wav").write_bytes(head + data)
    y, sr = flux.read_wav(tmp_path / "f.wav")
    assert np.allclose(x, y)


def test_ecriture_annulee_ne_laisse_rien(tmp_path):
    w = flux.WavWriter(tmp_path / "b.wav", 48000)
    w.write(np.zeros(100))
    w.abort()
    assert not list(tmp_path.iterdir())


def test_retard_mesure_et_compense():
    rng = np.random.default_rng(0)
    x = rng.standard_normal(48000).astype(np.float32) * 0.1
    d = np.concatenate([np.zeros(240, np.float32), x[:-240]])  # 5 ms de retard
    lag = flux.estimate_lag(x, d, 48000)
    assert lag == 240
    assert np.allclose(flux.shift(d, lag)[:-240], x[:-240])


def analyse_test(seconds=10.0, cough_at=None, speech=(2.0, 6.0)):
    n = int(seconds * 100)
    rms = np.full(n, -60.0, np.float32)
    parole = np.zeros(n, np.float32)
    a, b = int(speech[0] * 100), int(speech[1] * 100)
    rms[a:b] = -25
    parole[a:b] = 0.95
    times = np.arange(0.5, seconds, EV_HOP, dtype=np.float32)
    probs = np.zeros((len(times), len(CATEGORIES)), np.float32)
    if cough_at is not None:
        j = CATEGORIES.index("toux")
        probs[np.abs(times - cough_at) <= 0.5, j] = 0.9
        rms[int((cough_at - 0.15) * 100):int((cough_at + 0.15) * 100)] = -20
    ev_parole = np.where((times > speech[0] - 0.3) & (times < speech[1] + 0.3), 0.9, 0.02).astype(np.float32)
    return Analyse(seconds, rms, parole, times, probs, ev_parole)


def test_toux_attenuee_hors_parole_mais_pas_pendant():
    r = Reglages()
    a = analyse_test(cough_at=8.0)
    c = courbes(a, r)
    p = parametres(r)
    assert c["evt"][800] > p.evt_db * 0.8        # toux dans le silence : baissée
    assert c["evt"][400] == 0                    # milieu de la parole : intact
    a2 = analyse_test(cough_at=4.0)              # toux pendant que quelqu'un parle
    c2 = courbes(a2, r)
    assert c2["evt"][400] <= p.evt_voix_db + 1e-3


def test_transitions_progressives():
    c = courbes(analyse_test(cough_at=8.0), Reglages())["evt"]
    assert np.max(np.abs(np.diff(c))) < 8.0  # pas de saut brutal d'une tranche de 10 ms à l'autre


def test_preserver_voix_limite_le_debruitage_pendant_la_parole():
    r = Reglages()
    r.appliquer_preset("intensif")
    c = courbes(analyse_test(), r)
    p = parametres(r)
    assert c["fond"][400] <= p.fond_voix_db + 1e-3 < c["fond"][900]
    r.preserver_voix = False
    assert courbes(analyse_test(), r)["fond"][400] == pytest.approx(p.fond_db)


def test_presets_croissants():
    vals = []
    for key in ("leger", "equilibre", "intensif"):
        r = Reglages()
        r.appliquer_preset(key)
        vals.append(parametres(r))
    assert vals[0].fond_db < vals[1].fond_db < vals[2].fond_db
    assert vals[0].evt_voix_db <= vals[1].evt_voix_db <= vals[2].evt_voix_db
    assert Reglages().preset == "equilibre" and Reglages().intensite == PRESETS["equilibre"][1]


def test_mixage_sans_debruitage_rend_l_original():
    r = Reglages(fond=False, ponctuels=[], normaliser=False)
    a = analyse_test()
    x = np.random.default_rng(1).standard_normal(48000).astype(np.float32) * 0.05
    y = mixer(x, np.zeros_like(x), courbes(a, r), 0.0)
    assert np.allclose(x, y, atol=1e-6)


def test_normalisation_vise_le_niveau_cible():
    r = Reglages(fond=False, ponctuels=[])
    a = analyse_test()
    c = courbes(a, r)
    assert c["gain"][400] == pytest.approx(5.0, abs=1.5)  # parole à -25 dB -> cible -20 dB


def test_limiteur():
    y = limiteur(np.array([0.5, 1.5, -2.0], np.float32))
    assert y[0] == 0.5 and 0.89 < y[1] <= 0.99 and -0.99 <= y[2] < -0.89


def test_reglages_serialisation():
    r = Reglages(preset="leger", intensite=30, ponctuels=["toux", "inconnu"])
    back = Reglages.from_dict(r.to_dict())
    assert back.ponctuels == ["toux"] and back.preset == "leger"
    assert back.signature() != Reglages().signature()


def test_mode_automatique():
    a = analyse_test(cough_at=8.0)
    r, texte = choix_automatique(a)
    assert r.preset in ("leger", "equilibre") and "toux" in r.ponctuels and "musique" not in r.ponctuels
    assert "dB" in texte


def test_filtre_classique_reduit_le_souffle():
    rng = np.random.default_rng(2)
    t = np.arange(SR * 4) / SR
    voice = (np.sin(2 * np.pi * 220 * t) * (np.sin(2 * np.pi * 1.5 * t) > 0)).astype(np.float32) * 0.3
    noise = rng.standard_normal(len(t)).astype(np.float32) * 0.02
    y = Classique().process(voice + noise)
    assert len(y) == len(t)
    quiet = np.sin(2 * np.pi * 1.5 * t) < -0.2
    assert np.std(y[quiet]) < np.std(noise[quiet]) * 0.5
    loud = np.sin(2 * np.pi * 1.5 * t) > 0.2
    assert np.corrcoef(y[loud], voice[loud])[0, 1] > 0.95


SILERO = Path("/tmp/models/silero_vad.onnx")
DIALOGUE = Path("/tmp/dialogue.wav")


@pytest.mark.skipif(not (SILERO.exists() and DIALOGUE.exists()), reason="modèle Silero absent")
def test_silero_reconnait_la_parole():
    from verbatim.nettoyage.analyse import Silero, analyser_flux

    x, sr = flux.read_wav(DIALOGUE)
    assert sr == 16000
    silence = np.zeros(16000 * 2, np.float32)
    a = analyser_flux(iter([silence, x[: 16000 * 10]]), 12.0, Silero(SILERO), None)
    assert a.parole is not None and len(a.parole) == len(a.rms_db)
    assert a.parole[:180].mean() < 0.1 and a.parole[200:].mean() > 0.4


def test_bruit_bref_non_identifie_attenue_si_parasites():
    a = analyse_test()
    a.rms_db[850:880] = -22  # choc bref dans le silence, non reconnu par CED
    r = Reglages()
    assert courbes(a, r)["evt"][865] > 10
    r.ponctuels = [c for c in r.ponctuels if c != "parasites"]
    assert courbes(a, r)["evt"][865] == 0
    a.rms_db[300:500] = -22  # pendant la parole : jamais traité comme un bruit
    assert courbes(a, Reglages())["evt"][400] == 0


def test_ced_l_emporte_sur_silero_pour_une_toux_isolee():
    a = analyse_test(cough_at=8.0)
    a.parole[780:820] = 0.9          # Silero prend la toux pour de la voix
    r = Reglages()
    near = np.abs(a.ev_temps - 8.0) <= 0.6
    a.ev_parole[near] = 0.9           # si CED entendait aussi de la voix : prudence
    assert courbes(a, r)["evt"][800] <= parametres(r).evt_voix_db + 1e-3
    a.ev_parole[near] = 0.02          # CED : pas de parole dans cette fenêtre -> la toux est baissée
    assert courbes(a, r)["evt"][800] > parametres(r).evt_db * 0.8
    assert courbes(a, r)["evt"][400] == 0
