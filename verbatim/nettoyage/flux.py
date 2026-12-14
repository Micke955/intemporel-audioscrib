"""Lecture audio par morceaux (pour les enregistrements longs sans saturer la mémoire),
lecture et écriture de fichiers WAV (entiers 16/24/32 bits ou flottants)."""
from __future__ import annotations

import os
import struct
from pathlib import Path
from typing import Iterator

import numpy as np


def iter_audio(path: str, sr: int, start: float = 0.0, duration: float | None = None,
               block: float = 20.0) -> Iterator[np.ndarray]:
    """Décode n'importe quel fichier audio/vidéo en mono `sr` Hz, par blocs d'environ
    `block` secondes. `start`/`duration` permettent de ne lire qu'un extrait."""
    import av

    first = int(round(start * sr))
    remaining = int(round(duration * sr)) if duration is not None else None
    size = max(1, int(block * sr))
    with av.open(str(path)) as container:
        stream = next(s for s in container.streams if s.type == "audio")
        stream.thread_type = "AUTO"
        pos = 0  # position (en échantillons, à `sr`) du prochain échantillon décodé
        if first > 0 and stream.time_base is not None:
            try:
                container.seek(int(max(0.0, start - 1.0) / stream.time_base), stream=stream, any_frame=False, backward=True)
                pos = None  # connue au premier paquet décodé (pts)
            except Exception:
                container.seek(0)
                pos = 0
        resampler = av.AudioResampler(format="flt", layout="mono", rate=sr)
        pending: list[np.ndarray] = []
        have = 0

        def frames():
            try:
                for frame in container.decode(stream):
                    yield frame
            except av.error.InvalidDataError:  # fin de fichier abîmée : on garde ce qui a été lu
                return

        for frame in frames():
            if pos is None:
                pos = int(round(float(frame.pts * stream.time_base) * sr)) if frame.pts is not None else 0
            for out in resampler.resample(frame):
                data = out.to_ndarray().reshape(-1).astype(np.float32, copy=False)
                a, b = pos, pos + len(data)
                pos = b
                if b <= first:
                    continue
                if a < first:
                    data = data[first - a:]
                if remaining is not None:
                    data = data[:remaining]
                    remaining -= len(data)
                if len(data):
                    pending.append(data)
                    have += len(data)
                if have >= size:
                    yield np.concatenate(pending)
                    pending, have = [], 0
                if remaining is not None and remaining <= 0:
                    break
            if remaining is not None and remaining <= 0:
                break
        else:
            for out in resampler.resample(None):
                data = out.to_ndarray().reshape(-1).astype(np.float32, copy=False)
                if remaining is not None:
                    data = data[:remaining]
                pending.append(data)
        if pending:
            last = np.concatenate(pending)
            if len(last):
                yield last


def probe_duration(path: str) -> float:
    import av

    with av.open(str(path)) as container:
        stream = next(s for s in container.streams if s.type == "audio")
        if stream.duration is not None and stream.time_base is not None:
            return float(stream.duration * stream.time_base)
        if container.duration is not None:
            return container.duration / 1_000_000
    return 0.0


def windows(blocks: Iterator[np.ndarray], core: int, ctx: int) -> Iterator[tuple[int, np.ndarray, int, int]]:
    """Découpe un flux en fenêtres de `core` échantillons entourées de `ctx` échantillons
    de contexte de chaque côté (le débruiteur « s'échauffe » sur le contexte, qu'on jette
    ensuite : pas de raccord audible). Renvoie (début, segment, décalage du cœur, taille du cœur)."""
    it = iter(blocks)
    buf = np.zeros(0, dtype=np.float32)
    buf_start = 0
    pos = 0
    exhausted = False
    while True:
        need = pos + core + ctx
        while not exhausted and buf_start + len(buf) < need:
            try:
                buf = np.concatenate([buf, np.asarray(next(it), dtype=np.float32)])
            except StopIteration:
                exhausted = True
        end = buf_start + len(buf)
        if pos >= end:
            return
        a = max(buf_start, pos - ctx)
        b = min(end, pos + core + ctx)
        yield pos, buf[a - buf_start:b - buf_start], pos - a, min(core, end - pos)
        pos += core
        keep = max(buf_start, pos - ctx)
        buf = buf[keep - buf_start:]
        buf_start = keep


# ---------------------------------------------------------------- WAV

def read_wav(path: str | Path) -> tuple[np.ndarray, int]:
    """Lit un WAV (PCM 8/16/24/32 bits ou flottant 32/64 bits) et le renvoie en mono float32."""
    data = Path(path).read_bytes()
    if data[:4] not in (b"RIFF", b"RF64") or data[8:12] != b"WAVE":
        raise ValueError(f"{Path(path).name} n'est pas un fichier WAV")
    pos, fmt, raw = 12, None, None
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + size]
        if cid == b"fmt ":
            tag, channels, rate, _, _, bits = struct.unpack("<HHIIHH", body[:16])
            if tag == 0xFFFE and len(body) >= 26:  # WAVE_FORMAT_EXTENSIBLE
                tag = struct.unpack("<H", body[24:26])[0]
            fmt = (tag, channels, rate, bits)
        elif cid == b"data":
            raw = body if size != 0xFFFFFFFF else data[pos + 8:]
        pos += 8 + size + (size & 1)
    if fmt is None or raw is None:
        raise ValueError(f"{Path(path).name} : WAV incomplet")
    tag, channels, rate, bits = fmt
    width = bits // 8
    raw = raw[: len(raw) - len(raw) % (width * channels)]
    if tag == 3:
        x = np.frombuffer(raw, dtype="<f4" if bits == 32 else "<f8").astype(np.float32)
    elif tag == 1:
        if bits == 8:
            x = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128) / 128
        elif bits == 16:
            x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768
        elif bits == 24:
            b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
            v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
            v = np.where(v >= 1 << 23, v - (1 << 24), v)
            x = v.astype(np.float32) / (1 << 23)
        elif bits == 32:
            x = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648
        else:
            raise ValueError(f"WAV {bits} bits non pris en charge")
    else:
        raise ValueError(f"format WAV {tag} non pris en charge")
    if channels > 1:
        x = x.reshape(-1, channels).mean(axis=1)
    return x.astype(np.float32, copy=False), rate


class WavWriter:
    """Écrit un WAV mono 16 bits au fil de l'eau (fichier temporaire renommé à la fin :
    jamais de fichier à moitié écrit si le traitement est annulé)."""

    def __init__(self, path: str | Path, sr: int):
        self.path = Path(path)
        self.tmp = self.path.with_name(self.path.name + ".part")
        self.sr = sr
        self.frames = 0
        self.f = open(self.tmp, "wb")
        self.f.write(self._header(0))

    def _header(self, n: int) -> bytes:
        size = n * 2
        return (b"RIFF" + struct.pack("<I", 36 + size) + b"WAVE" + b"fmt " +
                struct.pack("<IHHIIHH", 16, 1, 1, self.sr, self.sr * 2, 2, 16) + b"data" + struct.pack("<I", size))

    def write(self, x: np.ndarray) -> None:
        pcm = np.clip(np.asarray(x, dtype=np.float32), -1.0, 1.0)
        self.f.write((pcm * 32767).astype("<i2").tobytes())
        self.frames += len(pcm)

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
            self.tmp.unlink(missing_ok=True)


def write_wav(path: str | Path, x: np.ndarray, sr: int) -> None:
    w = WavWriter(path, sr)
    w.write(x)
    w.close()


# ---------------------------------------------------------------- outils de signal

def resample_linear(x: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    """Rééchantillonnage simple (utilisé seulement pour l'analyse, jamais pour le son rendu)."""
    if sr_in == sr_out or len(x) == 0:
        return np.asarray(x, dtype=np.float32)
    n = int(round(len(x) * sr_out / sr_in))
    t = np.arange(n) * (sr_in / sr_out)
    return np.interp(t, np.arange(len(x)), x).astype(np.float32)


def estimate_lag(ref: np.ndarray, out: np.ndarray, sr: int, max_ms: float = 60.0) -> int:
    """Retard (en échantillons) de `out` par rapport à `ref`, par intercorrélation.
    Positif : `out` est en retard. 0 si le signal est trop faible pour conclure."""
    n = min(len(ref), len(out))
    if n < sr // 10:
        return 0
    a = ref[:n] - ref[:n].mean()
    b = out[:n] - out[:n].mean()
    if np.sqrt(np.mean(a * a)) < 1e-4 or np.sqrt(np.mean(b * b)) < 1e-4:
        return 0
    size = 1 << int(np.ceil(np.log2(2 * n)))
    corr = np.fft.irfft(np.fft.rfft(b, size) * np.conj(np.fft.rfft(a, size)), size)
    m = int(sr * max_ms / 1000)
    cand = np.concatenate([corr[-m:], corr[:m + 1]])
    lag = int(np.argmax(cand)) - m
    peak = cand[lag + m]
    if peak <= 0 or peak < 3 * np.median(np.abs(cand)):
        return 0
    return lag


def shift(x: np.ndarray, lag: int) -> np.ndarray:
    """Avance `x` de `lag` échantillons (compense un retard), même longueur."""
    if lag == 0:
        return x
    if lag > 0:
        return np.concatenate([x[lag:], np.zeros(lag, dtype=x.dtype)])
    return np.concatenate([np.zeros(-lag, dtype=x.dtype), x[:lag]])
