"""Analyse d'un enregistrement (à 16 kHz, par morceaux) : niveau sonore toutes les 10 ms,
probabilité de parole (Silero VAD) et bruits reconnus (CED, 527 sons d'AudioSet).
L'analyse ne dépend pas des réglages : elle est faite une fois puis gardée en cache."""
from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

SR = 16000
FRAME = 160            # 10 ms
VAD_FRAME = 512        # 32 ms (Silero)
EV_WIN = 1.0           # fenêtre de reconnaissance des bruits (s)
EV_HOP = 0.5

# Catégories proposées à l'utilisateur -> étiquettes AudioSet reconnues par CED.
PONCTUELS: dict[str, tuple[str, tuple[str, ...]]] = {
    "toux": ("Toux", ("Cough",)),
    "eternuement": ("Éternuements", ("Sneeze",)),
    "raclement": ("Raclements de gorge", ("Throat clearing",)),
    "respiration": ("Respirations fortes", ("Breathing", "Gasp", "Pant", "Wheeze", "Snort", "Sniff", "Sigh")),
    "clavier": ("Clavier et souris", ("Typing", "Computer keyboard", "Clicking", "Clickety-clack")),
    "manipulation": ("Manipulation du micro", ("Rustle", "Scratch", "Rub", "Tap", "Thump, thud", "Crumpling, crinkling",
                                               "Wind noise (microphone)")),
    "parasites": ("Bruits parasites (portes, objets, sonneries…)", (
        "Bang", "Slam", "Knock", "Door", "Clatter", "Dishes, pots, and pans", "Cutlery, silverware", "Beep, bleep",
        "Ding", "Telephone bell ringing", "Ringtone", "Buzzer", "Alarm clock", "Tick", "Hiccup", "Burping, eructation")),
    "musique": ("Musique de fond", ("Music",)),
}
# Bruits continus : traités par le débruiteur ; reconnus seulement pour le compte rendu.
FOND: dict[str, tuple[str, tuple[str, ...]]] = {
    "ventilation": ("Ventilation / climatisation", ("Mechanical fan", "Air conditioning")),
    "circulation": ("Circulation", ("Traffic noise, roadway noise", "Vehicle", "Car passing by", "Engine")),
    "souffle": ("Souffle, bourdonnement", ("Hiss", "White noise", "Pink noise", "Static", "Hum", "Mains hum")),
}
CATEGORIES = list(PONCTUELS) + list(FOND)


@dataclass
class Analyse:
    duree: float
    rms_db: np.ndarray                    # niveau par tranche de 10 ms (dBFS)
    parole: np.ndarray | None             # probabilité de parole par tranche de 10 ms (Silero), ou None
    ev_temps: np.ndarray = field(default_factory=lambda: np.zeros(0, np.float32))   # centres des fenêtres (s)
    ev_probs: np.ndarray = field(default_factory=lambda: np.zeros((0, len(CATEGORIES)), np.float32))
    ev_parole: np.ndarray = field(default_factory=lambda: np.zeros(0, np.float32))  # « Speech » selon CED
    moteurs: dict = field(default_factory=dict)  # modules utilisés

    # ---------- résumé ----------
    def masque_parole(self, seuil: float = 0.5) -> np.ndarray:
        if self.parole is not None:
            return self.parole >= seuil
        floor = self.bruit_db()
        return self.rms_db > floor + 10

    def bruit_db(self) -> float:
        if len(self.rms_db) == 0:
            return -90.0
        quiet = self.rms_db[self.parole < 0.2] if self.parole is not None and np.any(self.parole < 0.2) else self.rms_db
        return float(np.percentile(quiet, 20))

    def parole_db(self) -> float:
        m = self.masque_parole()
        if not np.any(m):
            return float(np.percentile(self.rms_db, 90)) if len(self.rms_db) else -90.0
        return float(np.percentile(self.rms_db[m], 60))

    def rapport_signal_bruit(self) -> float:
        return self.parole_db() - self.bruit_db()

    def detections(self, seuil: float = 0.35) -> dict[str, float]:
        """Durée (s) pendant laquelle chaque catégorie est reconnue."""
        out = {}
        if len(self.ev_temps) == 0:
            return out
        for j, cat in enumerate(CATEGORIES):
            n = int(np.sum(self.ev_probs[:, j] >= seuil))
            if n:
                out[cat] = n * EV_HOP
        return out

    # ---------- cache ----------
    def save(self, path: Path) -> None:
        np.savez_compressed(
            path, duree=self.duree, rms_db=self.rms_db.astype(np.float16),
            parole=self.parole.astype(np.float16) if self.parole is not None else np.zeros(0, np.float16),
            a_parole=self.parole is not None, ev_temps=self.ev_temps, ev_probs=self.ev_probs.astype(np.float16),
            ev_parole=self.ev_parole.astype(np.float16), categories=np.array(CATEGORIES),
            moteurs=np.array([f"{k}={v}" for k, v in self.moteurs.items()]),
        )

    @classmethod
    def load(cls, path: Path) -> "Analyse":
        d = np.load(path, allow_pickle=False)
        if list(d["categories"]) != CATEGORIES:
            raise ValueError("catégories modifiées")
        return cls(
            duree=float(d["duree"]), rms_db=d["rms_db"].astype(np.float32),
            parole=d["parole"].astype(np.float32) if bool(d["a_parole"]) else None,
            ev_temps=d["ev_temps"].astype(np.float32), ev_probs=d["ev_probs"].astype(np.float32),
            ev_parole=d["ev_parole"].astype(np.float32),
            moteurs=dict(s.split("=", 1) for s in d["moteurs"]),
        )


# ---------------------------------------------------------------- Silero VAD (onnxruntime)

class Silero:
    """Silero VAD : probabilité de parole par tranche de 32 ms (16 kHz)."""

    def __init__(self, model: Path, threads: int = 1):
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 1
        self.sess = ort.InferenceSession(str(model), opts, providers=["CPUExecutionProvider"])
        names = [i.name for i in self.sess.get_inputs()]
        self.v5 = "state" in names  # Silero v5 : entrée « state » unique et « sr »
        self.reset()

    def reset(self):
        if self.v5:
            self.state = np.zeros((2, 1, 128), np.float32)
        else:
            self.h = np.zeros((2, 1, 64), np.float32)
            self.c = np.zeros((2, 1, 64), np.float32)

    def probs(self, x: np.ndarray) -> np.ndarray:
        n = len(x) // VAD_FRAME
        out = np.zeros(n, np.float32)
        for i in range(n):
            frame = x[i * VAD_FRAME:(i + 1) * VAD_FRAME].reshape(1, -1).astype(np.float32)
            if self.v5:
                p, self.state = self.sess.run(None, {"input": frame, "state": self.state, "sr": np.array(SR, np.int64)})
            else:
                p, self.h, self.c = self.sess.run(None, {"x": frame, "h": self.h, "c": self.c})
            out[i] = float(np.asarray(p).reshape(-1)[0])
        return out


# ---------------------------------------------------------------- CED (sherpa-onnx)

class Etiqueteur:
    """Reconnaissance des sons (CED, AudioSet) : probabilité de chaque catégorie par fenêtre."""

    def __init__(self, model: Path, labels: Path, threads: int = 1):
        import sherpa_onnx

        config = sherpa_onnx.AudioTaggingConfig(
            model=sherpa_onnx.AudioTaggingModelConfig(ced=str(model), num_threads=threads, provider="cpu"),
            labels=str(labels), top_k=527,
        )
        self.tagger = sherpa_onnx.AudioTagging(config)
        names = {}
        for line in Path(labels).read_text(encoding="utf-8").splitlines()[1:]:
            parts = line.split(",", 2)
            if len(parts) == 3:
                names[parts[2].strip().strip('"')] = int(parts[0])
        self.index = names
        groups = {**PONCTUELS, **FOND}
        self.cols = [[names[n] for n in groups[c][1] if n in names] for c in CATEGORIES]
        self.speech = names.get("Speech", 0)

    def window(self, x: np.ndarray) -> tuple[np.ndarray, float]:
        stream = self.tagger.create_stream()
        stream.accept_waveform(SR, np.ascontiguousarray(x, dtype=np.float32))
        result = self.tagger.compute(stream)
        p = np.zeros(527, np.float32)
        for e in result:
            idx = getattr(e, "index", None)
            if idx is None:
                idx = self.index.get(getattr(e, "name", ""), -1)
            if 0 <= idx < 527:
                p[idx] = float(getattr(e, "prob", 0.0))
        cats = np.array([p[c].max() if c else 0.0 for c in self.cols], np.float32)
        return cats, float(p[self.speech])


# ---------------------------------------------------------------- analyse complète

def cle(audio_path: str, extra: str = "") -> str:
    st = os.stat(audio_path)
    raw = f"{os.path.abspath(audio_path)}|{st.st_size}|{int(st.st_mtime)}|{extra}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def dossier_cache() -> Path:
    from ..engine import data_dir

    path = data_dir() / "nettoyage"
    path.mkdir(parents=True, exist_ok=True)
    return path


def threads() -> int:
    return max(1, min(4, (os.cpu_count() or 2) - 1))


def analyser_flux(blocks, duree: float, vad: Silero | None, tagger: Etiqueteur | None,
                  progress=None, cancel=None) -> Analyse:
    """Analyse un flux 16 kHz (blocs numpy). `progress(texte, 0..1)`, `cancel()` -> bool."""
    from ..engine import Cancelled

    rms, vad_p, ev_t, ev_p, ev_s = [], [], [], [], []
    rest_rms = np.zeros(0, np.float32)
    rest_vad = np.zeros(0, np.float32)
    ev_buf = np.zeros(0, np.float32)
    ev_start = 0  # position (échantillons) de ev_buf[0]
    win, hop = int(EV_WIN * SR), int(EV_HOP * SR)
    next_win = 0
    done = 0
    started = time.monotonic()
    if vad:
        vad.reset()
    for x in blocks:
        if cancel and cancel():
            raise Cancelled()
        x = np.asarray(x, np.float32)
        buf = np.concatenate([rest_rms, x])
        n = len(buf) // FRAME
        if n:
            fr = buf[: n * FRAME].reshape(n, FRAME)
            rms.append(10 * np.log10(np.mean(fr * fr, axis=1) + 1e-10))
        rest_rms = buf[n * FRAME:]
        if vad:
            buf = np.concatenate([rest_vad, x])
            n = len(buf) // VAD_FRAME
            if n:
                vad_p.append(vad.probs(buf[: n * VAD_FRAME]))
            rest_vad = buf[n * VAD_FRAME:]
        if tagger:
            ev_buf = np.concatenate([ev_buf, x])
            while next_win + win <= ev_start + len(ev_buf):
                a = next_win - ev_start
                cats, sp = tagger.window(ev_buf[a:a + win])
                ev_t.append((next_win + win / 2) / SR)
                ev_p.append(cats)
                ev_s.append(sp)
                next_win += hop
                if cancel and cancel():
                    raise Cancelled()
            drop = max(0, next_win - ev_start)
            ev_buf = ev_buf[drop:]
            ev_start += drop
        done += len(x)
        if progress and duree > 0:
            frac = min(1.0, done / (duree * SR))
            elapsed = time.monotonic() - started
            eta = elapsed / frac - elapsed if frac > 0.02 else None
            progress(_texte("Analyse de l'enregistrement", done / SR, duree, eta), frac)
    # fin de l'enregistrement (morceau plus court qu'une fenêtre, après la dernière fenêtre complète)
    if tagger and len(ev_buf) > SR // 4 and (not ev_t or ev_start + len(ev_buf) > next_win - hop + win):
        cats, sp = tagger.window(ev_buf)
        ev_t.append((ev_start + len(ev_buf) / 2) / SR)
        ev_p.append(cats)
        ev_s.append(sp)
    rms_db = np.concatenate(rms).astype(np.float32) if rms else np.zeros(0, np.float32)
    parole = None
    if vad:
        p32 = np.concatenate(vad_p) if vad_p else np.zeros(0, np.float32)
        t10 = (np.arange(len(rms_db)) + 0.5) * FRAME / SR
        t32 = (np.arange(len(p32)) + 0.5) * VAD_FRAME / SR
        parole = np.interp(t10, t32, p32).astype(np.float32) if len(p32) else np.zeros(len(rms_db), np.float32)
    return Analyse(
        duree=done / SR, rms_db=rms_db, parole=parole,
        ev_temps=np.array(ev_t, np.float32),
        ev_probs=np.array(ev_p, np.float32).reshape(-1, len(CATEGORIES)),
        ev_parole=np.array(ev_s, np.float32),
        moteurs={"vad": "silero" if vad else "aucun", "bruits": "ced" if tagger else "aucun"},
    )


def _texte(label: str, fait: float, total: float, eta: float | None) -> str:
    from ..engine import _clock

    text = f"{label}… {_clock(fait)} / {_clock(total)}"
    if eta is not None and eta > 3:
        text += f" — encore {_clock(eta)} environ"
    return text


def charger_moteurs_analyse():
    """Charge Silero et CED s'ils sont installés et activés (sinon None : analyse réduite)."""
    from ..engine import log
    from . import modeles

    vad = tagger = None
    if modeles.utilisable("silero"):
        try:
            vad = Silero(modeles.chemin("silero"))
        except Exception as exc:
            log(f"Silero VAD indisponible : {exc!r}")
    if modeles.utilisable("ced"):
        try:
            d = modeles.dossier("ced")
            tagger = Etiqueteur(d / "model.int8.onnx", d / "class_labels_indices.csv", threads())
        except Exception as exc:
            log(f"CED indisponible : {exc!r}")
    return vad, tagger


def analyser(audio_path: str, progress=None, cancel=None, start: float = 0.0, duree: float | None = None) -> Analyse:
    """Analyse (en cache pour l'enregistrement entier)."""
    from .flux import iter_audio, probe_duration

    vad, tagger = charger_moteurs_analyse()
    signature = f"{'s' if vad else '-'}{'c' if tagger else '-'}v1"
    entier = start == 0.0 and duree is None
    cache = dossier_cache() / f"analyse-{cle(audio_path, signature)}.npz"
    if entier and cache.exists():
        try:
            return Analyse.load(cache)
        except Exception:
            cache.unlink(missing_ok=True)
    total = duree if duree is not None else max(probe_duration(audio_path) - start, 0.0)
    try:
        result = analyser_flux(iter_audio(audio_path, SR, start, duree), total, vad, tagger, progress, cancel)
    finally:
        del vad, tagger
    if entier:
        result.save(cache)
    return result
