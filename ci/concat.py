"""Assemble les phrases en un seul fichier et note qui parle quand (vérité de référence)."""
import json
import random
import struct
import sys
import wave
from pathlib import Path

random.seed(7)


def degrade(frames: bytes, gain: float) -> bytes:
    """Gain variable + léger souffle, comme un enregistreur posé sur une table."""
    samples = struct.unpack(f"<{len(frames) // 2}h", frames)
    out = [max(-32768, min(32767, int(s * gain + random.gauss(0, 180)))) for s in samples]
    return struct.pack(f"<{len(out)}h", *out)

out = Path(sys.argv[1] if len(sys.argv) > 1 else "ci/out")
lines = json.loads(Path("ci/dialogue.json").read_text(encoding="utf-8"))["lines"]
pause = b"\x00\x00" * int(16000 * 0.7)
truth, cursor = [], 0.8
with wave.open(str(out / "dialogue.wav"), "wb") as dst:
    dst.setnchannels(1)
    dst.setsampwidth(2)
    dst.setframerate(16000)
    dst.writeframes(b"\x00\x00" * int(16000 * 0.8))
    for i, (who, text) in enumerate(lines):
        with wave.open(str(out / f"ligne{i:02d}.wav"), "rb") as src:
            assert src.getframerate() == 16000 and src.getnchannels() == 1
            frames = src.readframes(src.getnframes())
        dur = len(frames) / 2 / 16000
        truth.append({"speaker": who, "start": round(cursor, 3), "end": round(cursor + dur, 3), "text": text})
        dst.writeframes(degrade(frames, random.uniform(0.6, 1.3)) + degrade(pause, 1.0))
        cursor += dur + 0.7
(out / "verite.json").write_text(json.dumps(truth, indent=1), encoding="utf-8")
print(f"dialogue.wav : {cursor:.1f} s, {len(lines)} phrases")
