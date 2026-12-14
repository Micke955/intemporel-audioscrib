"""Récupère deux vraies réunions du corpus AMI (CC BY 4.0) depuis le miroir Hugging Face
« diarizers-community/ami » quand le serveur d'Édimbourg ne répond pas. Écrit, pour les 10
premières minutes de chaque réunion, un WAV 16 kHz et un fichier RTTM (qui parle quand)."""
import io
import sys
import urllib.request
from pathlib import Path

import numpy as np

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
if len(list(out.glob("*.Mix-Headset.wav"))) >= 2:
    print("Réunions AMI déjà présentes")
    sys.exit(0)
url = "https://huggingface.co/datasets/diarizers-community/ami/resolve/main/ihm/test-00000-of-00003.parquet"
dest = out / "ami-test.parquet"
if not dest.exists():
    print("Téléchargement de", url, flush=True)
    urllib.request.urlretrieve(url, dest)
import pyarrow.parquet as pq  # noqa: E402

sys.path.insert(0, ".")
from verbatim.nettoyage.flux import iter_audio, write_wav  # noqa: E402

table = pq.read_table(dest)
print("Colonnes :", table.column_names, "lignes :", table.num_rows, flush=True)
LIMIT = 600.0
for i in range(min(2, table.num_rows)):
    row = {c: table.column(c)[i].as_py() for c in table.column_names}
    audio = row["audio"]
    raw = audio.get("bytes")
    name = Path(audio.get("path") or f"reunion{i}").stem.split(".")[0] or f"reunion{i}"
    tmp = out / f"{name}.source"
    tmp.write_bytes(raw)
    x = np.concatenate(list(iter_audio(str(tmp), 16000, 0, LIMIT)))
    tmp.unlink()
    write_wav(out / f"{name}.Mix-Headset.wav", x, 16000)
    lines = []
    for s, e, spk in zip(row["timestamps_start"], row["timestamps_end"], row["speakers"]):
        if s < LIMIT:
            lines.append(f"SPEAKER {name} 1 {s:.3f} {min(e, LIMIT) - s:.3f} <NA> <NA> {spk} <NA> <NA>")
    (out / f"{name}.rttm").write_text("\n".join(lines) + "\n")
    print(f"{name} : {len(x) / 16000:.0f} s, {len(lines)} tours de parole, {len(set(row['speakers']))} personnes", flush=True)
dest.unlink()
