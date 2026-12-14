"""Réglages, préréglages et rendu du nettoyage (non destructif, par morceaux, annulable)."""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from .analyse import CATEGORIES, EV_HOP, EV_WIN, FRAME, PONCTUELS, SR as SR16, Analyse
from .moteurs import SR

PRESETS = {
    "leger": ("Léger", 30, "Réduction modérée, voix les plus naturelles."),
    "equilibre": ("Équilibré", 55, "Compromis entre nettoyage et naturel des voix (recommandé)."),
    "intensif": ("Intensif", 85, "Nettoyage poussé : les voix peuvent paraître un peu artificielles."),
}
AVERTISSEMENT_INTENSIF = ("Le préréglage Intensif retire davantage de bruit, mais peut rendre les voix métalliques "
                          "ou étouffées, surtout quand le bruit couvre la parole. Compare toujours avec l'original.")
CIBLE_DB = -20.0     # niveau de parole visé après normalisation (dBFS)
VERSION = 1


@dataclass
class Reglages:
    mode: str = "auto"                 # auto | perso
    preset: str = "equilibre"
    intensite: int = 55                # 0..100
    fond: bool = True                  # bruits de fond continus (souffle, ventilation, circulation…)
    ponctuels: list[str] = field(default_factory=lambda: list(PONCTUELS))
    preserver_voix: bool = True
    normaliser: bool = True
    moteur: str = "auto"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "Reglages":
        r = cls()
        for k, v in (d or {}).items():
            if hasattr(r, k):
                setattr(r, k, v)
        r.ponctuels = [c for c in r.ponctuels if c in PONCTUELS]
        r.intensite = int(max(0, min(100, r.intensite)))
        return r

    def appliquer_preset(self, preset: str) -> None:
        self.preset = preset
        self.intensite = PRESETS[preset][1]

    def signature(self) -> str:
        return f"v{VERSION}|{self.preset}|{self.intensite}|{int(self.fond)}|{','.join(sorted(self.ponctuels))}|" \
               f"{int(self.preserver_voix)}|{int(self.normaliser)}"


def choix_automatique(a: Analyse, base: Reglages | None = None) -> tuple[Reglages, str]:
    """Mode automatique : préréglage et catégories selon ce que l'analyse a trouvé.
    Ne choisit jamais Intensif (risque d'altération) : l'utilisateur doit le demander."""
    r = Reglages.from_dict(base.to_dict() if base else None)
    r.mode = "auto"
    snr = a.rapport_signal_bruit()
    found = a.detections()
    r.appliquer_preset("leger" if snr >= 28 else "equilibre")
    r.fond = snr < 40 or any(k in found for k in ("ventilation", "circulation", "souffle"))
    if len(a.ev_temps):
        r.ponctuels = [c for c in PONCTUELS if found.get(c, 0) >= 1.0 and not (c == "musique" and found.get(c, 0) < 3)]
    r.preserver_voix = True
    r.normaliser = True
    from .analyse import FOND

    labels = {**PONCTUELS, **FOND}
    detail = ", ".join(f"{labels[c][0].lower()} ({_duree(s)})" for c, s in sorted(found.items(), key=lambda kv: -kv[1])[:6])
    texte = (f"Rapport parole / bruit : {snr:.0f} dB → préréglage {PRESETS[r.preset][0]}. "
             + (f"Bruits reconnus : {detail}." if detail else
                ("Aucun bruit ponctuel marquant reconnu." if len(a.ev_temps) else
                 "Détection des bruits ponctuels non installée (module CED).")))
    return r, texte


def _duree(s: float) -> str:
    return f"{s:.0f} s" if s < 90 else f"{s / 60:.0f} min"


# ---------------------------------------------------------------- courbes de traitement

@dataclass
class Parametres:
    fond_db: float          # atténuation maximale du bruit de fond (limite du débruiteur)
    fond_voix_db: float     # idem pendant la parole
    evt_db: float           # atténuation des bruits ponctuels
    evt_voix_db: float      # idem quand quelqu'un parle en même temps
    seuil: float            # probabilité à partir de laquelle un bruit est traité


def parametres(r: Reglages) -> Parametres:
    i = r.intensite / 100
    fond = 4 + 36 * i if r.fond else 0.0
    fond_voix = min(fond, 8 + 10 * i) if r.preserver_voix else fond
    evt = 8 + 27 * i
    evt_voix = (0.0 if i < 0.4 else 3.0 if i < 0.75 else 6.0) if r.preserver_voix else evt * 0.6
    # seuils établis sur de vrais bruits (ESC-50) : CED donne souvent 0,3 à 0,4 à une toux isolée
    return Parametres(fond, fond_voix, evt, evt_voix, 0.40 - 0.27 * i)


def _lisser(att: np.ndarray, elargir: int = 3, rampe: int = 7) -> np.ndarray:
    """Élargit les zones atténuées (on commence un peu avant le bruit) puis adoucit les
    transitions (fondus d'environ 70 ms) : aucune coupure audible."""
    if len(att) == 0 or not np.any(att):
        return att
    padded = np.pad(att, elargir, mode="edge")
    wide = np.max(np.lib.stride_tricks.sliding_window_view(padded, 2 * elargir + 1), axis=1)
    k = np.hanning(rampe + 2)[1:-1]
    k /= k.sum()
    return np.convolve(np.pad(wide, rampe // 2, mode="edge"), k, mode="valid")[: len(att)]


def courbes(a: Analyse, r: Reglages, debut: float = 0.0) -> dict[str, np.ndarray]:
    """Courbes par tranche de 10 ms : limite du débruiteur (dB), atténuation des bruits
    ponctuels (dB), gain de nivellement (dB). `debut` : décalage (s) si l'analyse
    porte sur un extrait."""
    p = parametres(r)
    n = len(a.rms_db)
    parole = a.masque_parole().astype(np.float32) if n else np.zeros(0, np.float32)
    if a.parole is None and len(a.ev_parole):  # sans Silero : la parole selon CED protège aussi
        parole = np.maximum(parole, _par_trame(a, a.ev_parole, n) >= 0.3)
    voix = _lisser(parole, 5, 9)  # 0..1, adouci

    fond = p.fond_db * (1 - voix) + p.fond_voix_db * voix

    att = np.zeros(n, np.float32)
    if len(a.ev_temps) and r.ponctuels:
        floor = a.bruit_db()
        audible = a.rms_db > floor + 4  # seules les tranches où le bruit s'entend sont baissées
        ced_voix = _par_trame(a, a.ev_parole, n) if len(a.ev_parole) else np.ones(n, np.float32)
        override = np.zeros(n, bool)
        for cat in r.ponctuels:
            j = CATEGORIES.index(cat)
            actif = _par_trame(a, a.ev_probs[:, j], n) >= p.seuil
            if cat != "musique":  # la musique peut être faible mais continue
                actif &= audible
            # Silero prend souvent une toux ou un souffle pour de la voix : quand CED reconnaît le
            # bruit et n'entend pas de parole dans la même fenêtre, c'est CED qui tranche.
            voix_ici = (parole > 0.5) & ~(actif & (ced_voix < 0.2))
            override |= actif & (ced_voix < 0.2)
            cible = np.where(voix_ici, p.evt_voix_db, p.evt_db)
            att = np.maximum(att, np.where(actif, cible, 0.0))
        if "parasites" in r.ponctuels:
            # bruits brefs hors parole que CED n'identifie pas (éternuement mal reconnu, choc…)
            inconnus = _bruits_brefs(a, parole, floor)
            att = np.maximum(att, np.where(inconnus, p.evt_db, 0.0))
        att = _lisser(att)
        # pendant la parole, jamais plus que la limite « voix » même après lissage
        voix_evt = _lisser((parole > 0.5) & ~override, 5, 9) if np.any(override) else voix
        att = np.minimum(att, p.evt_db * (1 - voix_evt) + p.evt_voix_db * voix_evt)

    gain = np.zeros(n, np.float32)
    if r.normaliser and n:
        speech_db = a.parole_db()
        globale = float(np.clip(CIBLE_DB - speech_db, -6.0, 18.0))
        # nivellement doux : rapproche les passages faibles et forts (voix âgées, éloignées du micro)
        lvl = np.where(parole > 0.5, a.rms_db, np.nan)
        win = 150  # 1,5 s
        valid = ~np.isnan(lvl)
        if valid.sum() > win:
            csum = np.concatenate([[0], np.cumsum(np.where(valid, lvl, 0.0))])
            ccount = np.concatenate([[0], np.cumsum(valid)])
            lo = np.clip(np.arange(n) - win // 2, 0, n)
            hi = np.clip(np.arange(n) + win // 2, 0, n)
            cnt = ccount[hi] - ccount[lo]
            local = np.where(cnt > 10, (csum[hi] - csum[lo]) / np.maximum(cnt, 1), speech_db)
            ecart = np.clip(speech_db - local, -6.0, 8.0) * 0.6
            ecart = np.convolve(np.pad(ecart, 25, mode="edge"), np.ones(51) / 51, mode="valid")[:n]
        else:
            ecart = np.zeros(n)
        gain = (globale + ecart).astype(np.float32)
    return {"fond": fond.astype(np.float32), "evt": att.astype(np.float32), "gain": gain}


def _bruits_brefs(a: Analyse, parole: np.ndarray, floor: float) -> np.ndarray:
    """Tranches d'un bruit bref (moins de 2 s), nettement au-dessus du fond, hors parole
    (ni Silero ni CED n'y entendent de voix)."""
    n = len(a.rms_db)
    cand = (a.rms_db > floor + 12) & (parole < 0.5)
    if a.parole is not None:
        cand &= a.parole < 0.3
    if len(a.ev_parole):
        cand &= _par_trame(a, a.ev_parole, n) < 0.3
    out = np.zeros(n, bool)
    i = 0
    while i < n:
        if cand[i]:
            j = i
            while j < n and cand[j]:
                j += 1
            if j - i <= 200:  # 2 s au plus : au-delà, c'est un bruit continu (traité par le débruiteur)
                out[i:j] = True
            i = j
        else:
            i += 1
    return out


def _par_trame(a: Analyse, values: np.ndarray, n: int) -> np.ndarray:
    """Valeurs par fenêtre (1 s, toutes les 0,5 s) -> valeurs par tranche de 10 ms (maximum
    des fenêtres qui couvrent la tranche)."""
    out = np.zeros(n, np.float32)
    if len(values) == 0:
        return out
    t = (np.arange(n) + 0.5) * FRAME / SR16
    for c, v in zip(a.ev_temps, values):
        lo = int(max(0, (c - EV_WIN / 2) * SR16 / FRAME))
        hi = int(min(n, (c + EV_WIN / 2) * SR16 / FRAME + 1))
        if hi > lo:
            out[lo:hi] = np.maximum(out[lo:hi], v)
    return out


def mixer(x: np.ndarray, d: np.ndarray, c: dict[str, np.ndarray], t0: float) -> np.ndarray:
    """Combine l'original `x` et sa version débruitée `d` (48 kHz, débutant à t0 s) selon
    les courbes : on remélange une part de l'original (limite d'atténuation), puis on
    applique les atténuations ponctuelles et le gain, avec un limiteur doux."""
    n = len(x)
    t = t0 + np.arange(n) / SR
    pos = t * SR16 / FRAME - 0.5
    idx = np.arange(len(c["fond"]), dtype=np.float64)
    if len(idx) == 0:
        return x.copy()
    fond = np.interp(pos, idx, c["fond"])
    evt = np.interp(pos, idx, c["evt"])
    gain = np.interp(pos, idx, c["gain"])
    w = 10 ** (-fond / 20)
    y = (1 - w) * d + w * x
    y *= 10 ** ((gain - evt) / 20)
    return limiteur(y).astype(np.float32)


def limiteur(y: np.ndarray, seuil: float = 0.89) -> np.ndarray:
    a = np.abs(y)
    over = a > seuil
    if not np.any(over):
        return y
    out = y.copy()
    room = 0.99 - seuil
    out[over] = np.sign(y[over]) * (seuil + room * np.tanh((a[over] - seuil) / room))
    return out


# ---------------------------------------------------------------- rendu

@dataclass
class Rendu:
    chemin: str
    moteur: str
    duree: float
    secondes: float
    note: str = ""
    retard_ms: float = 0.0


def fichier_nettoye(audio_path: str, r: Reglages, moteur: str) -> Path:
    from .analyse import cle, dossier_cache

    # nom unique à chaque rendu : la version précédente peut être ouverte dans le lecteur (Windows
    # refuse alors de la remplacer) ; l'ancienne est supprimée une fois la nouvelle adoptée.
    return dossier_cache() / f"nettoye-{cle(audio_path, r.signature() + '|' + moteur)}-{int(time.time() * 1000) % 10**10}.wav"


def rendre(audio_path: str, r: Reglages, analyse: Analyse, sortie: Path | None = None, debut: float = 0.0,
           duree: float | None = None, progress=None, cancel=None, origine_analyse: float = 0.0) -> Rendu:
    """Produit la version nettoyée (WAV 48 kHz 16 bits, même durée que l'original ou que
    l'extrait demandé). L'original n'est jamais touché. `origine_analyse` : instant (s) de
    l'enregistrement auquel commence l'analyse fournie (0 pour une analyse complète)."""
    from ..engine import Cancelled, _clock, log
    from . import moteurs
    from .flux import WavWriter, estimate_lag, iter_audio, shift, windows
    from .analyse import _texte

    c = courbes(analyse, r)
    engine, note = moteurs.charger(r.moteur) if r.fond else (moteurs.Classique(), "")
    if sortie is None:
        sortie = fichier_nettoye(audio_path, r, engine.nom)
    total = duree if duree is not None else analyse.duree - debut
    writer = WavWriter(sortie, SR)
    started = time.monotonic()
    lag = None
    done = 0
    try:
        for pos, seg, off, core in windows(iter_audio(audio_path, SR, debut, duree), engine.taille, engine.contexte):
            if cancel and cancel():
                raise Cancelled()
            if r.fond:
                d = engine.process(seg, cancel)
                if lag is None:  # retard du moteur, mesuré une fois sur un passage sonore
                    probe = slice(0, min(len(seg), SR * 8))
                    if np.sqrt(np.mean(seg[probe] ** 2)) > 1e-3:
                        lag = estimate_lag(seg[probe], d[probe], SR)
                        if lag:
                            log(f"Nettoyage : retard de {engine.nom} compensé ({lag / SR * 1000:.1f} ms)")
                if lag:
                    d = shift(d, lag)
            else:
                d = seg
            x = seg[off:off + core]
            y = mixer(x, d[off:off + core], c, pos / SR + debut - origine_analyse)
            writer.write(y)
            done += core
            if progress:
                frac = min(1.0, done / max(total * SR, 1))
                elapsed = time.monotonic() - started
                eta = elapsed / frac - elapsed if frac > 0.03 else None
                progress(_texte(f"Nettoyage ({moteurs.NOMS[engine.nom]})", done / SR, total, eta), frac)
        writer.close()
    except BaseException:
        writer.abort()
        raise
    finally:
        engine.close()
    secondes = time.monotonic() - started
    log(f"Nettoyage {engine.nom} : {_clock(done / SR)} traités en {secondes:.1f} s ({r.signature()})")
    return Rendu(str(sortie), engine.nom, done / SR, secondes, note, (lag or 0) / SR * 1000)
