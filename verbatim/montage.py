"""Montage audio de la séance (façon timeline de logiciel de montage) :

* la piste « Voix » est l'enregistrement de l'entretien ; chaque intervenant peut y être
  gardé, rendu muet (ses passages deviennent silencieux, la durée ne change pas) ou coupé
  (ses passages sont retirés, l'audio raccourcit) ;
* des pistes de musique ou de bruitage s'ajoutent par-dessus : chaque piste porte des clips
  que l'on place sur la timeline, que l'on raccourcit, répète en boucle, avec volume, fondus
  et baisse automatique quand quelqu'un parle.

Rien n'est jamais modifié dans les fichiers d'origine : le montage est décrit dans la séance
(``Project.montage``) et rendu dans un nouveau fichier."""
from __future__ import annotations

import hashlib
import json
import os
import struct
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

SR = 44100
GARDER, MUET, COUPER = "garder", "muet", "couper"
ACTIONS = {GARDER: "Garder", MUET: "Rendre muet", COUPER: "Couper"}
FONDU_COUPE = 0.012    # s, de part et d'autre d'une coupe (pas de clic)
FONDU_MUET = 0.04      # s
BAISSE_ATTAQUE = 0.35  # s : la musique commence à baisser avant que la voix arrive
BAISSE_RELACHE = 0.7   # s : et remonte doucement après
BAISSE_TROU = 0.8      # s : un silence plus court ne fait pas remonter la musique


def _id() -> str:
    return uuid.uuid4().hex[:8]


@dataclass
class Clip:
    fichier: str
    debut: float = 0.0          # position sur la timeline du montage (s)
    entree: float = 0.0         # point d'entrée dans le fichier (s)
    duree: float | None = None  # longueur sur la timeline (None : jusqu'à la fin du fichier, ou du montage si boucle)
    boucle: bool = False
    volume_db: float = 0.0
    fondu_entree: float = 1.5
    fondu_sortie: float = 2.5
    id: str = field(default_factory=_id)

    @classmethod
    def from_dict(cls, d: dict) -> "Clip":
        keys = cls.__dataclass_fields__
        return cls(**{k: v for k, v in d.items() if k in keys})


@dataclass
class Piste:
    nom: str = "Musique"
    clips: list[Clip] = field(default_factory=list)
    volume_db: float = -14.0
    muet: bool = False
    baisse: bool = True         # baisse automatique sous la voix
    baisse_db: float = 12.0
    id: str = field(default_factory=_id)

    @classmethod
    def from_dict(cls, d: dict) -> "Piste":
        keys = cls.__dataclass_fields__
        p = cls(**{k: v for k, v in d.items() if k in keys and k != "clips"})
        p.clips = [Clip.from_dict(c) for c in d.get("clips") or []]
        return p


@dataclass
class Montage:
    actions: dict[str, str] = field(default_factory=dict)  # intervenant -> garder / muet / couper
    pistes: list[Piste] = field(default_factory=list)
    voix_db: float = 0.0
    voix_nettoyee: bool = False

    @classmethod
    def from_dict(cls, d: dict | None) -> "Montage":
        d = d or {}
        return cls(actions={str(k): v for k, v in (d.get("actions") or {}).items() if v in ACTIONS},
                   pistes=[Piste.from_dict(p) for p in d.get("pistes") or []],
                   voix_db=float(d.get("voix_db", 0.0)), voix_nettoyee=bool(d.get("voix_nettoyee", False)))

    def to_dict(self) -> dict:
        d = asdict(self)
        d["actions"] = {k: v for k, v in self.actions.items() if v != GARDER}
        return d

    def vide(self) -> bool:
        return not any(v != GARDER for v in self.actions.values()) and not self.pistes and not self.voix_db

    def action(self, sid: str) -> str:
        return self.actions.get(sid, GARDER)

    def clip(self, cid: str) -> tuple[Piste, Clip] | None:
        for p in self.pistes:
            for c in p.clips:
                if c.id == cid:
                    return p, c
        return None


# ------------------------------------------------------------------ plan du montage

def fusion(zones, trou: float = 0.0) -> list[tuple[float, float]]:
    out: list[list[float]] = []
    for a, b in sorted((float(a), float(b)) for a, b in zones if b - a > 1e-3):
        if out and a <= out[-1][1] + trou:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


@dataclass
class Plan:
    duree_source: float
    coupes: list[tuple[float, float]]   # temps de l'enregistrement
    muets: list[tuple[float, float]]    # temps de l'enregistrement
    parole: list[tuple[float, float]]   # temps du montage (voix gardée et audible)

    @property
    def duree(self) -> float:
        return max(0.0, self.duree_source - sum(b - a for a, b in self.coupes))

    def vers_montage(self, t: float) -> float:
        """Temps de l'enregistrement -> temps du montage (un instant coupé tombe sur la coupe)."""
        retire = 0.0
        for a, b in self.coupes:
            if t <= a:
                break
            retire += min(t, b) - a
        return t - retire

    def vers_source(self, t: float) -> float:
        """Temps du montage -> temps de l'enregistrement."""
        for a, b in self.coupes:
            if t < a:
                break
            t += b - a
        return t


def plan(turns, montage: Montage, duree_source: float) -> Plan:
    """`turns` : répliques triées (objets avec start, end, speaker)."""
    turns = sorted(turns, key=lambda t: t.start)
    coupes, muets, parole = [], [], []
    for i, t in enumerate(turns):
        action = montage.action(t.speaker)
        suivante = turns[i + 1].start if i + 1 < len(turns) else max(duree_source, t.end)
        fin = suivante if suivante > t.start else max(t.end, t.start)
        if action == COUPER:
            # la réplique et le silence qui la suit : la réponse enchaîne naturellement
            coupes.append((t.start, fin))
        elif action == MUET:
            muets.append((t.start, min(t.end, fin)))
        else:
            parole.append((t.start, t.end))
    coupes = [(max(0.0, a), min(duree_source, b)) for a, b in fusion(coupes)] if duree_source else fusion(coupes)
    muets = fusion(muets)
    p = Plan(duree_source, coupes, muets, [])
    # parole audible, ramenée sur la timeline du montage (sans ce qui a été coupé)
    zones = []
    for a, b in parole:
        for x, y in _moins(a, b, coupes):
            zones.append((p.vers_montage(x), p.vers_montage(y)))
    p.parole = fusion(zones, BAISSE_TROU)
    return p


def _moins(a: float, b: float, zones) -> list[tuple[float, float]]:
    out, cur = [], a
    for x, y in zones:
        if y <= cur or x >= b:
            continue
        if x > cur:
            out.append((cur, x))
        cur = max(cur, y)
    if cur < b:
        out.append((cur, b))
    return out


# ------------------------------------------------------------------ gains

def enveloppe(t: np.ndarray, zones, fondu: float) -> np.ndarray:
    """1 dans les zones, 0 ailleurs, rampes en cosinus de `fondu` secondes à l'extérieur."""
    w = np.zeros(len(t))
    if not len(t):
        return w
    for a, b in zones:
        if t[-1] < a - fondu or t[0] > b + fondu:
            continue
        if fondu > 0:
            up = np.clip((t - (a - fondu)) / fondu, 0, 1)
            down = np.clip(((b + fondu) - t) / fondu, 0, 1)
            w = np.maximum(w, 0.5 - 0.5 * np.cos(np.pi * np.minimum(up, down)))
        else:
            w = np.maximum(w, ((t >= a) & (t < b)).astype(float))
    return w


def baisse_gain(t: np.ndarray, parole, baisse_db: float) -> np.ndarray:
    """Gain de la musique : baisse de `baisse_db` quand quelqu'un parle (attaque avant la voix,
    relâche lente après)."""
    w = np.zeros(len(t))
    for a, b in parole:
        if t[-1] < a - BAISSE_ATTAQUE or t[0] > b + BAISSE_RELACHE:
            continue
        up = np.clip((t - (a - BAISSE_ATTAQUE)) / BAISSE_ATTAQUE, 0, 1)
        down = np.clip(((b + BAISSE_RELACHE) - t) / BAISSE_RELACHE, 0, 1)
        w = np.maximum(w, 0.5 - 0.5 * np.cos(np.pi * np.minimum(up, down)))
    return 10 ** (-baisse_db * w / 20)


def gain_attenuation(t: np.ndarray, zones) -> np.ndarray:
    from .nettoyage.manuel import gain

    return gain(t, zones)


def db(x: float) -> float:
    return float(10 ** (x / 20))


def longueur(clip: Clip, duree_fichier: float, duree_montage: float) -> float:
    """Longueur du clip sur la timeline."""
    utile = max(0.0, duree_fichier - clip.entree)
    if clip.duree is not None:
        return max(0.0, clip.duree if clip.boucle else min(clip.duree, utile))
    if clip.boucle:
        return max(0.0, duree_montage - clip.debut)
    return utile


def gain_clip(t_local: np.ndarray, clip: Clip, long: float) -> np.ndarray:
    """Volume et fondus d'un clip (t_local : temps depuis le début du clip)."""
    g = np.full(len(t_local), db(clip.volume_db))
    if clip.fondu_entree > 0:
        g *= np.clip(t_local / clip.fondu_entree, 0, 1) ** 2
    if clip.fondu_sortie > 0:
        g *= np.clip((long - t_local) / clip.fondu_sortie, 0, 1) ** 2
    return g


def limiter(x: np.ndarray) -> np.ndarray:
    """Évite la saturation sans écraser le son : au-delà de 0,9 la courbe s'arrondit."""
    a = np.abs(x)
    over = a > 0.9
    if over.any():
        x = x.copy()
        x[over] = np.sign(x[over]) * (0.9 + 0.1 * np.tanh((a[over] - 0.9) / 0.1))
    return x


# ------------------------------------------------------------------ lecture des fichiers

def decode_stereo(path: str, sr: int = SR, cancel=None) -> np.ndarray:
    """Fichier audio entier en stéréo int16 (n, 2), pour les musiques et bruitages."""
    import av

    blocs = []
    with av.open(str(path)) as container:
        stream = next(s for s in container.streams if s.type == "audio")
        stream.thread_type = "AUTO"
        resampler = av.AudioResampler(format="s16", layout="stereo", rate=sr)

        def push(frames):
            for out in frames:
                blocs.append(out.to_ndarray().reshape(-1, 2).copy())

        try:
            for i, frame in enumerate(container.decode(stream)):
                push(resampler.resample(frame))
                if cancel and i % 200 == 0 and cancel():
                    from .engine import Cancelled
                    raise Cancelled()
        except av.error.InvalidDataError:
            pass
        push(resampler.resample(None))
    return np.concatenate(blocs) if blocs else np.zeros((0, 2), np.int16)


def apercu(x: np.ndarray, par_seconde: int = 50, sr: int = SR) -> np.ndarray:
    """Crête par tranche (0..1) pour dessiner la forme d'onde d'un clip."""
    if not len(x):
        return np.zeros(0, np.float32)
    pas = max(1, sr // par_seconde)
    n = len(x) // pas
    m = np.abs(x[: n * pas].astype(np.float32)).max(axis=1).reshape(n, pas).max(axis=1) / 32768
    return np.sqrt(np.clip(m, 0, 1)).astype(np.float32)


class StereoWav:
    """WAV stéréo 16 bits écrit au fil de l'eau (fichier temporaire renommé à la fin)."""

    def __init__(self, path: str | Path, sr: int = SR):
        self.path = Path(path)
        self.tmp = self.path.with_name(self.path.name + ".part")
        self.sr, self.frames = sr, 0
        self.f = open(self.tmp, "wb")
        self.f.write(self._header(0))

    def _header(self, n: int) -> bytes:
        size = n * 4
        return (b"RIFF" + struct.pack("<I", 36 + size) + b"WAVE" + b"fmt " +
                struct.pack("<IHHIIHH", 16, 1, 2, self.sr, self.sr * 4, 4, 16) + b"data" + struct.pack("<I", size))

    def write(self, x: np.ndarray) -> None:
        self.f.write((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
        self.frames += len(x)

    def close(self) -> Path:
        self.f.seek(0)
        self.f.write(self._header(self.frames))
        self.f.close()
        os.replace(self.tmp, self.path)
        return self.path

    def abort(self) -> None:
        try:
            self.f.close()
        finally:
            Path(self.tmp).unlink(missing_ok=True)


# ------------------------------------------------------------------ rendu

class Mixeur:
    """Ajoute les pistes de musique à un morceau de la timeline du montage."""

    def __init__(self, montage: Montage, parole, duree: float, sons: dict[str, np.ndarray], sr: int = SR):
        self.sr = sr
        self.parole = parole
        self.items = []
        for piste in montage.pistes:
            if piste.muet:
                continue
            for clip in piste.clips:
                son = sons.get(clip.fichier)
                if son is None or not len(son):
                    continue
                long = longueur(clip, len(son) / sr, duree)
                if long <= 0:
                    continue
                self.items.append((piste, clip, son, long))

    def ajouter(self, out: np.ndarray, t0: float) -> None:
        """`out` (n, 2) commence à `t0` secondes du montage."""
        n = len(out)
        t1 = t0 + n / self.sr
        baisses: dict[float, np.ndarray] = {}
        for piste, clip, son, long in self.items:
            a, b = max(t0, clip.debut), min(t1, clip.debut + long)
            if b <= a:
                continue
            i0, i1 = int(round((a - t0) * self.sr)), int(round((b - t0) * self.sr))
            if i1 <= i0:
                continue
            k = np.arange(i0, i1)
            t_local = (t0 + k / self.sr) - clip.debut
            e0 = int(round(clip.entree * self.sr))
            utile = len(son) - e0
            if utile <= 0:
                continue
            idx = np.round(t_local * self.sr).astype(np.int64)
            idx = e0 + (idx % utile if clip.boucle else np.minimum(idx, utile - 1))
            g = gain_clip(t_local, clip, long) * db(piste.volume_db)
            if piste.baisse and piste.baisse_db > 0 and self.parole:
                key = piste.baisse_db
                if key not in baisses:
                    baisses[key] = baisse_gain(t0 + np.arange(n) / self.sr, self.parole, piste.baisse_db)
                g = g * baisses[key][i0:i1]
            out[i0:i1] += son[idx].astype(np.float32) / 32768 * g[:, None]


def signature(project, montage: Montage, source: str) -> str:
    """Empreinte de tout ce qui change le son rendu (pour ne pas refaire un rendu identique)."""
    data = {"m": montage.to_dict(), "src": source, "t": [(t.start, t.end, t.speaker) for t in project.turns],
            "att": project.attenuations}
    for f in [source] + [c.fichier for p in montage.pistes for c in p.clips]:
        try:
            st = os.stat(f)
            data[f] = (st.st_size, int(st.st_mtime))
        except OSError:
            data[f] = None
    return hashlib.sha1(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()[:16]


def rendre(project, montage: Montage, source: str, sortie: str | Path, progress=None, cancel=None,
           sons: dict[str, np.ndarray] | None = None, attenuations=None) -> Path:
    """Rend le montage dans un WAV stéréo (44,1 kHz). La source n'est jamais modifiée."""
    from .engine import Cancelled
    from .nettoyage.flux import iter_audio, probe_duration

    duree_source = project.duration or 0.0
    try:
        duree_source = max(duree_source, probe_duration(source))
    except Exception:
        pass
    pl = plan(project.turns, montage, duree_source)
    sons = dict(sons or {})
    for piste in montage.pistes:
        for clip in piste.clips:
            if clip.fichier not in sons and os.path.exists(clip.fichier):
                if progress:
                    progress(f"Lecture de {Path(clip.fichier).name}…", 0.0)
                sons[clip.fichier] = decode_stereo(clip.fichier, cancel=cancel)
    mix = Mixeur(montage, pl.parole, pl.duree, sons)
    voix = db(montage.voix_db)
    w = StereoWav(sortie)
    pos_src = 0      # échantillons lus dans l'enregistrement
    pos_out = 0      # échantillons écrits dans le montage
    try:
        for block in iter_audio(source, SR):
            if cancel and cancel():
                raise Cancelled()
            t = (pos_src + np.arange(len(block))) / SR
            pos_src += len(block)
            g = np.full(len(block), voix)
            if attenuations:
                g *= gain_attenuation(t, attenuations)
            if pl.muets:
                g *= 1 - enveloppe(t, pl.muets, FONDU_MUET)
            garde = np.ones(len(block), bool)
            if pl.coupes:
                g *= 1 - enveloppe(t, pl.coupes, FONDU_COUPE)
                for a, b in pl.coupes:
                    garde &= ~((t >= a) & (t < b))
            v = (block * g)[garde]
            out = np.repeat(v[:, None], 2, axis=1).astype(np.float32)
            mix.ajouter(out, pos_out / SR)
            w.write(limiter(out))
            pos_out += len(out)
            if progress and pl.duree_source:
                progress("Montage en cours…", min(1.0, pos_src / SR / pl.duree_source))
        # musique qui dépasse la fin de la voix (fondu de sortie d'un générique, par ex.)
        fin = max([c.debut + long for _, c, _, long in mix.items] + [0.0])
        while pos_out / SR < fin - 1e-3:
            if cancel and cancel():
                raise Cancelled()
            n = min(int(10 * SR), int(round((fin - pos_out / SR) * SR)))
            if n <= 0:
                break
            out = np.zeros((n, 2), np.float32)
            mix.ajouter(out, pos_out / SR)
            w.write(limiter(out))
            pos_out += n
        w.close()
    except BaseException:
        w.abort()
        raise
    return Path(sortie)


def en_mp3(wav: str | Path, mp3: str | Path, debit: int = 192_000) -> Path:
    """Convertit le WAV rendu en MP3 (fichier temporaire renommé à la fin)."""
    import av

    mp3 = Path(mp3)
    tmp = mp3.with_name(mp3.name + ".part")
    try:
        with av.open(str(wav)) as src, av.open(str(tmp), "w", format="mp3") as dst:
            ist = next(s for s in src.streams if s.type == "audio")
            ost = dst.add_stream("mp3", rate=SR)
            ost.bit_rate = debit
            try:
                ost.layout = "stereo"
            except Exception:
                pass
            resampler = av.AudioResampler(format=ost.format.name if ost.format else "s16p", layout="stereo", rate=SR)
            for frame in src.decode(ist):
                frame.pts = None
                for f in resampler.resample(frame):
                    for packet in ost.encode(f):
                        dst.mux(packet)
            for f in resampler.resample(None):
                for packet in ost.encode(f):
                    dst.mux(packet)
            for packet in ost.encode(None):
                dst.mux(packet)
        os.replace(tmp, mp3)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return mp3
