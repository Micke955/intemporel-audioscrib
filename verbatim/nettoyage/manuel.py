"""Passages atténués à la main (toux, bruit gênant) : l'utilisateur indique un moment,
le logiciel repère le bruit à l'intérieur (sans toucher aux mots) puis baisse seulement ce
passage, avec des fondus. Non destructif : un nouveau fichier est produit."""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np

ATTENUATION_DB = 35.0
FONDU = 0.03          # s
SR_ANALYSE = 16000


def normaliser_zones(zones) -> list[tuple[float, float]]:
    """Trie et fusionne les passages qui se chevauchent."""
    out: list[list[float]] = []
    for a, b in sorted((float(min(z)), float(max(z))) for z in zones if abs(z[1] - z[0]) > 0.01):
        if out and a <= out[-1][1] + 0.02:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(round(a, 3), round(b, 3)) for a, b in out]


def gain(t: np.ndarray, zones, att_db: float = ATTENUATION_DB, fondu: float = FONDU) -> np.ndarray:
    """Gain (linéaire) à chaque instant `t` : 1 hors des passages, -att_db dedans, fondus en cosinus."""
    db = np.zeros(len(t))
    for a, b in zones:
        if t[-1] < a - fondu or t[0] > b + fondu:
            continue
        up = np.clip((t - (a - fondu)) / fondu, 0, 1)
        down = np.clip(((b + fondu) - t) / fondu, 0, 1)
        w = 0.5 - 0.5 * np.cos(np.pi * np.minimum(up, down))
        db = np.minimum(db, -att_db * w)
    return (10 ** (db / 20)).astype(np.float32)


def appliquer_zones(source: str, sortie: Path, zones, sr: int = 48000, progress=None, cancel=None, duree: float = 0.0) -> Path:
    """Recopie `source` (original ou version nettoyée) en baissant les passages : rapide,
    rien d'autre ne change (même durée, même synchronisation)."""
    from ..engine import Cancelled
    from .flux import WavWriter, iter_audio

    zones = normaliser_zones(zones)
    w = WavWriter(sortie, sr)
    pos = 0
    try:
        for block in iter_audio(source, sr):
            if cancel and cancel():
                raise Cancelled()
            t = (pos + np.arange(len(block))) / sr
            w.write(block * gain(t, zones) if zones else block)
            pos += len(block)
            if progress and duree:
                progress("Atténuation des passages choisis…", min(1.0, pos / sr / duree))
        w.close()
    except BaseException:
        w.abort()
        raise
    return Path(sortie)


def reperer_bruits(audio: str, debut: float, fin: float) -> list[tuple[float, float]]:
    """Dans le passage indiqué, repère les bruits forts et sans voix (toux, éternuement,
    choc) : beaucoup d'aigus et un niveau proche de celui de la parole, alors qu'une
    consonne (« ch », « s ») est faible. Les mots autour sont laissés intacts."""
    from .flux import iter_audio

    marge = 2.0
    a0 = max(0.0, debut - marge)
    x = np.concatenate(list(iter_audio(audio, SR_ANALYSE, a0, (fin - a0) + marge)) or [np.zeros(1, np.float32)])
    n, hop = 320, 160
    k = (len(x) - n) // hop + 1
    if k < 5:
        return []
    idx = np.arange(n)[None, :] + hop * np.arange(k)[:, None]
    p = np.abs(np.fft.rfft(x[idx] * np.hanning(n), axis=1)) ** 2 + 1e-12
    f = np.fft.rfftfreq(n, 1 / SR_ANALYSE)
    lvl = 10 * np.log10(p.sum(1))
    aigus = p[:, f > 2500].sum(1) / p.sum(1)
    t = a0 + (np.arange(k) * hop + n / 2) / SR_ANALYSE
    voiced = (aigus < 0.1) & (lvl > np.percentile(lvl, 60) - 6)
    ref = float(np.median(lvl[voiced])) if voiced.sum() > 10 else float(np.percentile(lvl, 75))
    bruit = (aigus > 0.25) & (lvl > ref - 10)
    dedans = (t >= debut) & (t <= fin)
    bruit &= dedans
    # regroupe (trous de 60 ms au plus), garde ce qui dure au moins 120 ms
    zones: list[list[float]] = []
    for i in np.flatnonzero(bruit):
        if zones and t[i] - zones[-1][1] <= 0.06:
            zones[-1][1] = t[i]
        else:
            zones.append([t[i], t[i]])
    zones = [z for z in zones if z[1] - z[0] >= 0.12]
    # le « hm » sonore qui termine souvent une toux : plus fort que la parole, collé au bruit
    for z in zones:
        suite = (t > z[1]) & (t <= z[1] + 0.15) & (lvl > ref + 6)
        if suite.any():
            z[1] = float(t[suite].max())
    return normaliser_zones([(z[0] - 0.02, z[1] + 0.03) for z in zones])


def texte_temps(s: float) -> str:
    m, r = divmod(max(0.0, s), 60)
    return f"{int(m)}:{r:04.1f}".replace(".", ",")


def lire_temps(texte: str) -> float:
    """« 9:35,6 », « 9:35.6 », « 575.6 » ou « 1:02:03 » -> secondes."""
    parts = texte.strip().replace(",", ".").split(":")
    vals = [float(p) for p in parts if p != ""]
    s = 0.0
    for v in vals:
        s = s * 60 + v
    return s


def signature(zones) -> str:
    return ";".join(f"{a:.2f}-{b:.2f}" for a, b in normaliser_zones(zones)) + f"|{int(time.time())}"
