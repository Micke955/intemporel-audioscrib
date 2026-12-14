"""Moteurs de réduction du bruit. Tous travaillent à 48 kHz, morceau par morceau, et
rendent un signal de même longueur (le retard éventuel est mesuré puis compensé)."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

SR = 48000

NOMS = {
    "auto": "Automatique (le meilleur disponible)",
    "deepfilternet3": "DeepFilterNet3",
    "dpdfnet": "DPDFNet",
    "classique": "Filtre classique (sans IA)",
}
# Ordre de préférence en mode automatique (établi par les mesures des tests Windows).
PREFERENCE = ("deepfilternet3", "dpdfnet", "classique")


class Classique:
    """Réduction du souffle constant par masque spectral (aucun modèle à télécharger).
    Le profil de bruit est estimé sur les passages les plus calmes de chaque morceau."""

    nom = "classique"
    taille = SR * 30
    contexte = SR // 2

    def process(self, x: np.ndarray, cancel=None) -> np.ndarray:
        n_fft, hop = 1536, 384
        if len(x) < n_fft * 2:
            return x.copy()
        window = np.hanning(n_fft).astype(np.float32)
        pad = np.concatenate([np.zeros(n_fft, np.float32), x, np.zeros(n_fft, np.float32)])
        frames = 1 + (len(pad) - n_fft) // hop
        idx = np.arange(n_fft)[None, :] + hop * np.arange(frames)[:, None]
        spec = np.fft.rfft(pad[idx] * window, axis=1)
        mag = np.abs(spec)
        energy = mag.sum(axis=1)
        quiet = mag[energy <= np.percentile(energy, 15)]
        noise = np.median(quiet, axis=0) if len(quiet) else np.percentile(mag, 10, axis=0)
        snr = mag / (noise[None, :] * 1.5 + 1e-9)
        gain = np.clip(1.0 - 1.0 / np.maximum(snr, 1e-3) ** 2, 0.0, 1.0)
        k = np.ones(5, np.float32) / 5  # lissage temporel : évite le « bruit musical »
        gain = np.apply_along_axis(lambda g: np.convolve(g, k, mode="same"), 0, gain)
        spec *= gain
        out = np.fft.irfft(spec, n_fft, axis=1) * window
        y = np.zeros(len(pad), np.float32)
        norm = np.zeros(len(pad), np.float32)
        for i in range(frames):
            y[i * hop:i * hop + n_fft] += out[i]
            norm[i * hop:i * hop + n_fft] += window * window
        y = y / np.maximum(norm, 1e-6)
        return y[n_fft:n_fft + len(x)].astype(np.float32)

    def close(self):
        pass


class DPDFNet:
    """DPDFNet (Ceva, Apache 2.0) via sherpa-onnx, déjà utilisé par le logiciel."""

    nom = "dpdfnet"
    taille = SR * 30
    contexte = SR

    def __init__(self, model: Path, threads: int = 1):
        import sherpa_onnx

        config = sherpa_onnx.OfflineSpeechDenoiserConfig(
            model=sherpa_onnx.OfflineSpeechDenoiserModelConfig(
                dpdfnet=sherpa_onnx.OfflineSpeechDenoiserDpdfNetModelConfig(model=str(model), attenuation_limit_db=0.0),
                num_threads=threads, debug=False, provider="cpu",
            )
        )
        if not config.validate():
            raise RuntimeError("configuration DPDFNet invalide")
        self.denoiser = sherpa_onnx.OfflineSpeechDenoiser(config)

    def process(self, x: np.ndarray, cancel=None) -> np.ndarray:
        out = self.denoiser.run(np.ascontiguousarray(x, dtype=np.float32), SR)
        y = np.asarray(out.samples, dtype=np.float32)
        if out.sample_rate != SR:
            from .flux import resample_linear

            y = resample_linear(y, out.sample_rate, SR)
        return _same_length(y, len(x))

    def close(self):
        self.denoiser = None


class DeepFilterNet3:
    """DeepFilterNet3 (MIT/Apache 2.0) : programme officiel `deep-filter`, lancé en arrière-plan
    sur des morceaux d'une minute (option -D : compensation du retard du modèle)."""

    nom = "deepfilternet3"
    taille = SR * 60
    contexte = SR

    def __init__(self, exe: Path):
        self.exe = Path(exe)
        self.tmp = Path(tempfile.mkdtemp(prefix="dfn-"))

    def process(self, x: np.ndarray, cancel=None) -> np.ndarray:
        import time

        from ..engine import Cancelled
        from .flux import read_wav, write_wav

        src = self.tmp / "morceau.wav"
        out_dir = self.tmp / "sortie"
        out_dir.mkdir(exist_ok=True)
        dst = out_dir / src.name
        dst.unlink(missing_ok=True)
        write_wav(src, x, SR)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        log_path = self.tmp / "sortie.txt"
        with open(log_path, "w", encoding="utf-8", errors="replace") as logf:
            proc = subprocess.Popen([str(self.exe), "-D", "-o", str(out_dir), str(src)], stdout=logf, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, creationflags=flags)
            limit = time.monotonic() + max(120, len(x) / SR * 3)
            while proc.poll() is None:
                if (cancel and cancel()) or time.monotonic() > limit:
                    proc.kill()
                    proc.wait()
                    if cancel and cancel():
                        raise Cancelled()
                    raise RuntimeError("DeepFilterNet3 ne répond plus (délai dépassé)")
                time.sleep(0.05)
        if proc.returncode != 0 or not dst.exists():
            msg = log_path.read_text(encoding="utf-8", errors="replace")[-400:]
            raise RuntimeError(f"DeepFilterNet3 a échoué ({proc.returncode}) : {msg}")
        y, sr = read_wav(dst)
        if sr != SR:
            from .flux import resample_linear

            y = resample_linear(y, sr, SR)
        return _same_length(y, len(x))

    def close(self):
        import shutil

        shutil.rmtree(self.tmp, ignore_errors=True)


def _same_length(y: np.ndarray, n: int) -> np.ndarray:
    if len(y) >= n:
        return y[:n]
    return np.concatenate([y, np.zeros(n - len(y), np.float32)])


def candidats(choix: str) -> list[str]:
    from . import modeles

    if choix != "auto":
        ordre = [choix] + [m for m in PREFERENCE if m != choix]
    else:
        ordre = list(PREFERENCE)
    return [m for m in ordre if m == "classique" or modeles.utilisable(m)]


def charger(choix: str):
    """Charge le moteur demandé ; s'il manque ou échoue, le suivant (le filtre classique
    est toujours disponible). Renvoie (moteur, avertissement éventuel)."""
    from ..engine import log
    from . import modeles
    from .analyse import threads

    ordre = candidats(choix)
    note = "" if choix in ("auto", "classique") or (ordre and ordre[0] == choix) else \
        f"{NOMS.get(choix, choix)} n'est pas installé ou est désactivé : {NOMS[ordre[0]]} utilisé à la place."
    for nom in ordre:
        try:
            if nom == "deepfilternet3":
                return DeepFilterNet3(modeles.chemin("deepfilternet3")), note
            if nom == "dpdfnet":
                return DPDFNet(modeles.chemin("dpdfnet"), threads()), note
            return Classique(), note
        except Exception as exc:
            log(f"Moteur {nom} indisponible : {exc!r}")
            note = f"{NOMS[nom]} n'a pas pu démarrer : remplacé par le moteur suivant."
    return Classique(), note
