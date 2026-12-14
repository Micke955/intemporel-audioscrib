"""Banc d'essai de la séparation des intervenants (machines Windows de test).

Situations : 1 voix, 2 voix différentes, 2 voix proches (deux voix d'homme), 3 voix,
paroles qui se chevauchent, et deux vraies réunions (corpus AMI, CC BY 4.0, 10 premières
minutes). Mesures : nombre d'intervenants trouvés et taux d'erreur de séparation (DER,
marge de 0,25 s), pour chaque modèle d'empreinte vocale.

Usage : python ci/bench_intervenants.py ci/out/voix DOSSIER_AMI ci/out/intervenants [modèle …]
"""
from __future__ import annotations

import itertools
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, ".")
from verbatim import engine  # noqa: E402
from verbatim.nettoyage.flux import iter_audio, read_wav, write_wav  # noqa: E402

SR = 16000
voices_dir, ami_dir, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
models = sys.argv[4:] or list(engine.EMBEDDINGS)
out.mkdir(parents=True, exist_ok=True)
rng = np.random.default_rng(3)


def log(msg):
    print(msg, flush=True)
    with open(out / "rapport.txt", "a", encoding="utf-8") as f:
        f.write(msg + "\n")


def voice(name_part: str) -> list[np.ndarray]:
    d = next(p for p in sorted(voices_dir.iterdir()) if name_part.lower() in p.name.lower())
    return [read_wav(f)[0] for f in sorted(d.glob("ligne*.wav"))]


def build(name: str, order: list[tuple[str, int]], overlap: float = 0.0) -> tuple[Path, list[tuple[float, float, str]]]:
    voices = {v: voice(v) for v in {o[0] for o in order}}
    total = int(sum(len(voices[v][i % len(voices[v])]) for v, i in order) + SR * (2 + 0.8 * len(order)))
    x = np.zeros(total, np.float32)
    truth, cur = [], int(0.6 * SR)
    for k, (v, i) in enumerate(order):
        line = voices[v][i % len(voices[v])]
        line = line / max(np.abs(line).max(), 1e-6) * rng.uniform(0.3, 0.6)
        start = cur
        if overlap and k > 0 and k % 3 == 0:  # la personne suivante commence avant que l'autre ait fini
            start = max(0, cur - int(overlap * SR))
        x[start:start + len(line)] += line
        truth.append((start / SR, (start + len(line)) / SR, v))
        cur = start + len(line) + int(rng.uniform(0.4, 1.0) * SR)
    x = x[:cur + SR // 2]
    x += rng.standard_normal(len(x)).astype(np.float32) * 0.003
    path = out / f"{name}.wav"
    write_wav(path, x, SR)
    return path, truth


def rttm(path: Path, limit: float) -> list[tuple[float, float, str]]:
    segs = []
    for line in path.read_text().splitlines():
        p = line.split()
        if len(p) > 8 and p[0] == "SPEAKER":
            s, d = float(p[3]), float(p[4])
            if s < limit:
                segs.append((s, min(s + d, limit), p[7]))
    return segs


def der(truth, hyp, duration: float, collar: float = 0.25) -> dict:
    n = int(duration * 100) + 1
    spk_t = sorted({t[2] for t in truth})
    spk_h = sorted({h[2] for h in hyp})
    R = np.zeros((len(spk_t), n), bool)
    H = np.zeros((max(1, len(spk_h)), n), bool)
    score = np.ones(n, bool)
    for s, e, k in truth:
        R[spk_t.index(k), int(s * 100):int(e * 100)] = True
        for b in (s, e):
            score[max(0, int((b - collar) * 100)):int((b + collar) * 100)] = False
    for s, e, k in hyp:
        H[spk_h.index(k), int(s * 100):int(e * 100)] = True
    R, H = R[:, score], H[:, score]
    n_ref = R.sum(0)
    n_hyp = H.sum(0)
    total = n_ref.sum()
    miss_fa = np.maximum(n_ref - n_hyp, 0).sum() + np.maximum(n_hyp - n_ref, 0).sum()
    overlap = (R[:, None, :] & H[None, :, :]).sum(-1)  # [ref, hyp]
    best = 0
    nt, nh = len(spk_t), len(spk_h)
    if nh:
        if max(nt, nh) <= 7:
            if nh >= nt:
                for perm in itertools.permutations(range(nh), nt):
                    best = max(best, sum(overlap[i, j] for i, j in enumerate(perm)))
            else:
                for perm in itertools.permutations(range(nt), nh):
                    best = max(best, sum(overlap[i, j] for j, i in enumerate(perm)))
        else:  # beaucoup d'intervenants : association gloutonne
            pairs = sorted(((overlap[i, j], i, j) for i in range(nt) for j in range(nh)), reverse=True)
            ui, uj = set(), set()
            for v, i, j in pairs:
                if i not in ui and j not in uj:
                    ui.add(i)
                    uj.add(j)
                    best += v
    correct = best
    confusion = np.minimum(n_ref, n_hyp).sum() - correct
    return {"der": round(float((miss_fa + confusion) / max(total, 1)), 4), "trouves": len(spk_h), "attendus": len(spk_t)}


cases = []
F, M1, M2 = "Zira", "David", "Mark"
cases.append(("1-voix", *build("1-voix", [(F, i) for i in range(10)])))
cases.append(("2-voix-differentes", *build("2-voix-differentes", [((F, M1)[i % 2], i) for i in range(12)])))
cases.append(("2-voix-proches", *build("2-voix-proches", [((M1, M2)[i % 2], i) for i in range(12)])))
cases.append(("3-voix", *build("3-voix", [((F, M1, M2)[i % 3], i) for i in range(15)])))
cases.append(("chevauchements", *build("chevauchements", [((F, M1)[i % 2], i) for i in range(12)], overlap=1.0)))
for wav in sorted(ami_dir.glob("*.Mix-Headset.wav"))[:2]:
    meeting = wav.name.split(".")[0]
    ref = ami_dir / f"{meeting}.rttm"
    if ref.exists():
        x = np.concatenate(list(iter_audio(str(wav), SR, 0, 600)))
        path = out / f"ami-{meeting}.wav"
        write_wav(path, x, SR)
        cases.append((f"ami-{meeting}", path, rttm(ref, 600.0)))
if not any(c[0].startswith("ami-") for c in cases):
    log("Aucune réunion AMI disponible : essai sur vraies réunions ignoré")

results = []
for model in models:
    for name, path, truth in cases:
        audio = engine.load_audio(str(path))
        dur = len(audio) / SR
        n_true = len({t[2] for t in truth})
        for mode, n in (("auto", 0), ("impose", n_true)):
            if mode == "impose" and n_true == 1:
                continue
            t = time.monotonic()
            settings = engine.Settings(num_speakers=n, embedding=model)
            try:
                segs = engine.diarize(audio, settings, lambda *_: None)
            except Exception as exc:
                log(f"{model:<20} {name:<22} {mode:<7} ÉCHEC {exc!r}")
                continue
            hyp = [(s.start, s.end, s.speaker) for s in segs] or [(0.0, dur, "seul")]
            m = der(truth, hyp, dur)
            m.update({"modele": model, "cas": name, "mode": mode, "secondes": round(time.monotonic() - t, 1)})
            results.append(m)
            log(f"{model:<20} {name:<22} {mode:<7} DER={m['der'] * 100:5.1f} %  intervenants {m['trouves']}/{m['attendus']}  ({m['secondes']} s)")

summary = {}
for model in models:
    rows = [r for r in results if r["modele"] == model]
    auto = [r for r in rows if r["mode"] == "auto"]
    summary[model] = {
        "der_moyen_auto": round(float(np.mean([r["der"] for r in auto])), 4) if auto else None,
        "der_moyen_impose": round(float(np.mean([r["der"] for r in rows if r["mode"] == "impose"])), 4) if rows else None,
        "nombre_juste_auto": f"{sum(r['trouves'] == r['attendus'] for r in auto)}/{len(auto)}",
        "secondes": round(sum(r["secondes"] for r in rows), 1),
    }
    log(f"RÉSUMÉ {model:<20} {json.dumps(summary[model], ensure_ascii=False)}")
(out / "rapport.json").write_text(json.dumps({"resultats": results, "resume": summary}, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- précision au mot près
# Ce qui compte pour l'écrit : chaque mot est-il attribué à la bonne personne ?
from verbatim.align import group_turns, label_words  # noqa: E402

mots_res = []


def mot_precision(truth, labelled) -> float:
    spk_t = sorted({t[2] for t in truth})
    spk_h = sorted({s for _, s in labelled})
    mat = np.zeros((len(spk_h), len(spk_t)))
    total = 0
    for w, s in labelled:
        c = (w.start + w.end) / 2
        act = [t[2] for t in truth if t[0] <= c <= t[1]]
        if len(act) != 1:
            continue
        mat[spk_h.index(s), spk_t.index(act[0])] += 1
        total += 1
    if not total:
        return 0.0
    best = 0
    small, large = (spk_h, spk_t) if len(spk_h) <= len(spk_t) else (spk_t, spk_h)
    if len(large) <= 7:
        for perm in itertools.permutations(range(len(large)), len(small)):
            if len(spk_h) <= len(spk_t):
                v = sum(mat[i, j] for i, j in enumerate(perm))
            else:
                v = sum(mat[j, i] for i, j in enumerate(perm))
            best = max(best, v)
    return best / total


default = engine.DEFAULT_EMBEDDING
for name, path, truth in cases:
    if name == "1-voix":
        continue
    audio = engine.load_audio(str(path))
    t = time.monotonic()
    lang = "en"
    words, _ = engine.transcribe(audio, engine.Settings(language=lang, quality="rapide"), lambda *_: None)
    n_true = len({x[2] for x in truth})
    for mode, n in (("auto", 0), ("impose", n_true)):
        settings = engine.Settings(num_speakers=n, embedding=default)
        segs = engine.diarize(audio, settings, lambda *_: None)
        base = label_words(words, segs)
        _, emb_model = engine.diarization_models(lambda *_: None, None, default)
        v_fix = engine.refine_labels(audio, base, emb_model, phrases_on=False) if len({s for _, s in base}) > 1 else base
        v_tet = engine.refine_labels(audio, base, emb_model, phrases_on=False, tetes=True) if len({s for _, s in base}) > 1 else base
        row = {"cas": name, "mode": mode, "mots": len(base),
               "origine": round(mot_precision(truth, base), 4),
               "recalage": round(mot_precision(truth, v_fix), 4),
               "tetes": round(mot_precision(truth, v_tet), 4)}
        mots_res.append(row)
        log(f"MOTS {name:<22} {mode:<7} bien attribués : séparation seule {row['origine'] * 100:5.1f} %  "
            f"+ recalage {row['recalage'] * 100:5.1f} %  + têtes de phrase {row['tetes'] * 100:5.1f} %  ({len(base)} mots)")
for key in ("origine", "recalage", "tetes"):
    log(f"MOTS moyenne {key:<9} {np.mean([r[key] for r in mots_res]) * 100:5.1f} %")
(out / "mots.json").write_text(json.dumps(mots_res, ensure_ascii=False, indent=1), encoding="utf-8")
