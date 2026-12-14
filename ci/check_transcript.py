"""Compare une transcription produite par IntemporelAudioScrib à la vérité de référence."""
import itertools
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, ".")
from verbatim.model import Project  # noqa: E402

project_path, truth_path = sys.argv[1], sys.argv[2]
min_speaker_acc = float(sys.argv[3]) if len(sys.argv) > 3 else 0.85
project = Project.load(project_path)
truth = json.loads(Path(truth_path).read_text(encoding="utf-8"))


def true_speaker(t):
    for seg in truth:
        if seg["start"] - 0.3 <= t <= seg["end"] + 0.3:
            return seg["speaker"]
    return None


words = [(w, t.speaker) for t in project.turns for w in t.words]
ids = project.speaker_ids()
best = 0.0
for perm in itertools.permutations(ids, min(2, len(ids))):
    mapping = dict(zip(perm, "AB"))
    scored = [(mapping.get(spk) == true_speaker((w.start + w.end) / 2)) for w, spk in words if true_speaker((w.start + w.end) / 2)]
    if scored:
        best = max(best, sum(scored) / len(scored))

norm = lambda s: re.sub(r"[^a-z ]", " ", s.lower()).split()
ref = [w for seg in truth for w in norm(seg["text"])]
hyp = norm(" ".join(t.text for t in project.turns))
found = sum(1 for w in set(ref) if w in set(hyp)) / len(set(ref))

result = {
    "intervenants_trouves": len(ids),
    "mots_bien_attribues": round(best, 3),
    "vocabulaire_retrouve": round(found, 3),
    "repliques": len(project.turns),
}
print(json.dumps(result, ensure_ascii=False))
ok = len(ids) == 2 and best >= min_speaker_acc and found >= 0.85
print("RÉUSSI" if ok else "ÉCHEC")
sys.exit(0 if ok else 1)
