import numpy as np

from verbatim.nettoyage import flux, manuel


def test_temps():
    assert manuel.lire_temps("9:35,6") == 575.6
    assert manuel.lire_temps("1:00:02") == 3602
    assert manuel.lire_temps("12.5") == 12.5
    assert manuel.texte_temps(575.6) == "9:35,6"


def test_zones_fusionnees():
    assert manuel.normaliser_zones([(5, 6), (1, 2), (5.5, 7)]) == [(1.0, 2.0), (5.0, 7.0)]


def test_gain_avec_fondus():
    t = np.arange(0, 3, 0.001)
    g = manuel.gain(t, [(1.0, 2.0)])
    assert g[500] == 1.0 and g[1500] < 0.02
    assert np.max(np.abs(np.diff(g))) < 0.2  # pas de coupure brutale
    assert 0.02 < g[985] < 1.0  # en plein fondu


def test_appliquer_zones_meme_duree(tmp_path, monkeypatch):
    x = (np.sin(np.arange(48000 * 3) / 7) * 0.5).astype(np.float32)
    monkeypatch.setattr(flux, "iter_audio", lambda src, sr, *a, **k: iter([x[:50000], x[50000:]]))
    out = manuel.appliquer_zones("src", tmp_path / "o.wav", [(1.0, 2.0)])
    y, sr = flux.read_wav(out)
    assert len(y) == len(x) and sr == 48000
    assert np.abs(y[int(1.5 * sr)]) < 0.02 and np.allclose(y[:40000], x[:40000], atol=1e-3)


def test_reperer_toux_sans_toucher_la_voix(monkeypatch):
    sr = 16000
    rng = np.random.default_rng(0)
    t = np.arange(sr * 6) / sr
    voix = np.zeros_like(t)
    for a, b in ((0.5, 2.0), (3.2, 5.0)):  # deux phrases « voisées » (harmoniques graves)
        m = (t >= a) & (t < b)
        voix[m] = 0.3 * np.sin(2 * np.pi * 180 * t[m]) + 0.15 * np.sin(2 * np.pi * 360 * t[m])
    toux = np.zeros_like(t)
    m = (t >= 2.4) & (t < 2.8)  # toux : bruit large bande, fort
    toux[m] = rng.standard_normal(m.sum()) * 0.3
    x = (voix + toux).astype(np.float32)
    monkeypatch.setattr(flux, "iter_audio", lambda src, s, start=0.0, duration=None, **k:
                        iter([x[int(start * s):int((start + duration) * s) if duration else None]]))
    zones = manuel.reperer_bruits("f", 1.0, 5.0)
    assert len(zones) == 1
    a, b = zones[0]
    assert 2.3 <= a <= 2.45 and 2.75 <= b <= 2.9
