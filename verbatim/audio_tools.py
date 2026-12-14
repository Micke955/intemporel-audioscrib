"""Traitements audio en numpy : voix renforcée pour l'écoute et forme d'onde de l'éditeur."""
from __future__ import annotations

import hashlib
import os
import wave
from pathlib import Path

import numpy as np

SR = 16000


def cache_dir() -> Path:
    from .engine import data_dir

    path = data_dir() / "cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _cache_key(audio_path: str, kind: str) -> str:
    st = os.stat(audio_path)
    raw = f"{os.path.abspath(audio_path)}|{st.st_size}|{int(st.st_mtime)}|{kind}|v1"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- voix renforcée

def enhance(samples: np.ndarray, sr: int = SR, progress=None) -> np.ndarray:
    """Coupe le grave (< 90 Hz), réduit le souffle constant, égalise le volume des
    passages faibles et forts, puis normalise. Traitement par blocs de 30 s."""
    x = np.asarray(samples, dtype=np.float32)
    n_fft, hop = 512, 128
    window = np.hanning(n_fft).astype(np.float32)
    freqs = np.fft.rfftfreq(n_fft, 1 / sr)

    # Profil de bruit : 10e centile des magnitudes sur un échantillon de l'enregistrement.
    probe = x[: sr * 120] if len(x) > sr * 120 else x
    noise = np.percentile(np.abs(_stft(probe, n_fft, hop, window)), 10, axis=0) if len(probe) > n_fft else np.zeros(len(freqs))

    block, pad = sr * 30, n_fft * 4
    out = np.zeros_like(x)
    total = max(1, (len(x) + block - 1) // block)
    for k, start in enumerate(range(0, len(x), block)):
        a, b = max(0, start - pad), min(len(x), start + block + pad)
        seg = x[a:b]
        if len(seg) < n_fft:
            out[start:start + len(seg)] = seg
            continue
        spec = _stft(seg, n_fft, hop, window)
        mag = np.abs(spec)
        gain = np.clip(1.0 - 1.6 * noise[None, :] / np.maximum(mag, 1e-8), 0.12, 1.0)
        gain = _smooth_time(gain, 3)
        gain[:, freqs < 90] = 0.0
        y = _istft(spec * gain, n_fft, hop, window, len(seg))
        keep_a, keep_b = start - a, start - a + min(block, len(x) - start)
        out[start:start + (keep_b - keep_a)] = y[keep_a:keep_b]
        if progress:
            progress((k + 1) / total)

    out = _level(out, sr)
    peak = float(np.max(np.abs(out))) if len(out) else 0.0
    if peak > 0:
        out = out * (0.89 / peak)
    return out.astype(np.float32)


def _stft(x, n_fft, hop, window):
    frames = 1 + (len(x) - n_fft) // hop
    idx = np.arange(n_fft)[None, :] + hop * np.arange(frames)[:, None]
    return np.fft.rfft(x[idx] * window[None, :], axis=1)


def _istft(spec, n_fft, hop, window, length):
    frames = spec.shape[0]
    chunks = np.fft.irfft(spec, n=n_fft, axis=1).astype(np.float32) * window[None, :]
    out = np.zeros(length, dtype=np.float32)
    norm = np.zeros(length, dtype=np.float32)
    idx = np.arange(n_fft)[None, :] + hop * np.arange(frames)[:, None]
    np.add.at(out, idx, chunks)
    np.add.at(norm, idx, np.broadcast_to(window ** 2, chunks.shape))
    return out / np.maximum(norm, 1e-6)


def _smooth_time(g, width):
    if width <= 1 or g.shape[0] < width:
        return g
    kernel = np.ones(width, dtype=np.float32) / width
    padded = np.pad(g, ((width // 2, width - 1 - width // 2), (0, 0)), mode="edge")
    c = np.cumsum(padded, axis=0, dtype=np.float64)
    c = np.vstack([np.zeros((1, g.shape[1])), c])
    return ((c[width:] - c[:-width]) / width).astype(np.float32)


def _level(x, sr, frame_ms=50, target=0.1, max_gain=8.0):
    """Compresseur doux : remonte les passages faibles, calme les forts."""
    f = max(1, int(sr * frame_ms / 1000))
    n = len(x) // f
    if n < 2:
        return x
    rms = np.sqrt(np.mean(x[: n * f].reshape(n, f) ** 2, axis=1) + 1e-10)
    speech = rms > np.percentile(rms, 10) * 2.5
    gain = np.clip(target / rms, 0.5, max_gain)
    gain[~speech] = np.minimum(gain[~speech], 1.5)  # ne pas gonfler le silence
    # lissage (attaque/relâchement ≈ 0,3 s)
    k = 6
    gain = np.convolve(gain, np.ones(k) / k, mode="same")
    env = np.interp(np.arange(len(x)), (np.arange(n) + 0.5) * f, gain).astype(np.float32)
    return x * env


def write_wav(path: str | Path, samples: np.ndarray, sr: int = SR) -> None:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
    tmp = Path(str(path) + ".tmp")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    os.replace(tmp, path)


def enhanced_file(audio_path: str, progress=None) -> str:
    """Chemin d'une version « voix renforcée » de l'enregistrement (calculée une fois, gardée en cache)."""
    target = cache_dir() / f"voix-{_cache_key(audio_path, 'enhance')}.wav"
    if target.exists():
        return str(target)
    from .engine import load_audio

    samples = load_audio(audio_path)
    write_wav(target, enhance(samples, SR, progress))
    return str(target)


# ---------------------------------------------------------------- forme d'onde

def peaks(samples: np.ndarray, bins: int = 3000) -> np.ndarray:
    """Amplitude (0..1) de `bins` tranches de l'enregistrement."""
    x = np.abs(np.asarray(samples, dtype=np.float32))
    if len(x) == 0:
        return np.zeros(bins, dtype=np.float32)
    bins = min(bins, len(x))
    edges = np.linspace(0, len(x), bins + 1).astype(int)
    out = np.maximum.reduceat(x, edges[:-1]) if bins > 0 else np.zeros(0)
    ref = np.percentile(out, 98) or 1.0
    return np.clip(out / ref, 0, 1).astype(np.float32)


def waveform(audio_path: str, bins: int = 3000) -> np.ndarray:
    target = cache_dir() / f"onde-{_cache_key(audio_path, f'peaks{bins}')}.npy"
    if target.exists():
        try:
            return np.load(target)
        except Exception:
            pass
    from .engine import load_audio

    data = peaks(load_audio(audio_path), bins)
    np.save(target, data)
    return data
