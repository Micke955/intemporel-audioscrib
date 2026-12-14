"""Banc d'essai du nettoyage audio (machines Windows de test).

Fabrique des scènes à partir des phrases de synthèse vocale (ci/out/ligneXX.wav), de vrais
bruits enregistrés (base ESC-50 : toux, éternuements, respirations, clavier, souris, coups
à la porte, tic-tac) et de bruits de fond (souffle, ventilateur). Chaque piste est connue
séparément : on mesure objectivement ce que chaque moteur retire et ce qu'il abîme.

Usage : python ci/bench_nettoyage.py ci/out CHEMIN_ESC50 ci/out/nettoyage
"""
from __future__ import annotations

import csv
import json
import sys
import threading
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, ".")
from verbatim import engine  # noqa: E402
from verbatim.nettoyage import modeles, moteurs  # noqa: E402
from verbatim.nettoyage.analyse import CATEGORIES, analyser  # noqa: E402
from verbatim.nettoyage.flux import estimate_lag, iter_audio, read_wav, write_wav  # noqa: E402
from verbatim.nettoyage.pipeline import Reglages, parametres, rendre  # noqa: E402

SR = 16000
RNG = np.random.default_rng(42)
ESC_CLASSES = {
    "coughing": "toux", "sneezing": "eternuement", "breathing": "respiration", "keyboard_typing": "clavier",
    "mouse_click": "clavier", "door_wood_knock": "parasites", "clock_tick": "parasites",
}

src_dir, esc_dir, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
report: dict = {"scenes": {}, "essais": [], "notes": []}


def log(msg: str) -> None:
    print(msg, flush=True)
    with open(out / "rapport.txt", "a", encoding="utf-8") as f:
        f.write(msg + "\n")


def load16(path: Path) -> np.ndarray:
    return np.concatenate(list(iter_audio(str(path), SR)))


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64)) + 1e-12))


def db(v: float) -> float:
    return 20 * np.log10(max(v, 1e-9))


def si_sdr(ref: np.ndarray, est: np.ndarray) -> float:
    ref = ref - ref.mean()
    est = est - est.mean()
    a = np.dot(est, ref) / (np.dot(ref, ref) + 1e-12)
    target = a * ref
    noise = est - target
    return 10 * np.log10((np.dot(target, target) + 1e-12) / (np.dot(noise, noise) + 1e-12))


def pink(n: int) -> np.ndarray:
    spec = np.fft.rfft(RNG.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / SR)
    spec /= np.sqrt(np.maximum(f, 20))
    x = np.fft.irfft(spec, n)
    return (x / rms(x)).astype(np.float32)


def fan(n: int) -> np.ndarray:
    t = np.arange(n) / SR
    spec = np.fft.rfft(RNG.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / SR)
    spec *= 1 / (1 + (f / 400) ** 2)  # souffle grave d'un ventilateur
    x = np.fft.irfft(spec, n)
    x = x / rms(x) + 0.25 * np.sin(2 * np.pi * 100 * t) + 0.12 * np.sin(2 * np.pi * 200 * t + 1)
    return (x / rms(x)).astype(np.float32)


def esc_events() -> dict[str, list[np.ndarray]]:
    meta = next(esc_dir.rglob("esc50.csv"))
    audio_dir = meta.parent.parent / "audio"
    found: dict[str, list[np.ndarray]] = {k: [] for k in ESC_CLASSES}
    with open(meta, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["category"] in found and len(found[row["category"]]) < 6:
                x = load16(audio_dir / row["filename"])
                # la seconde la plus forte du clip (le son lui-même), avec fondus
                win = SR
                if len(x) > win:
                    e = np.convolve(x * x, np.ones(win // 10), mode="valid")[:: SR // 20]
                    k = int(np.argmax(e)) * (SR // 20)
                    a = max(0, min(len(x) - win, k - win // 3))
                    x = x[a:a + win]
                fade = np.hanning(800)
                x[:400] *= fade[:400]
                x[-400:] *= fade[400:]
                if rms(x) > 1e-4:
                    found[row["category"]].append(x.astype(np.float32))
    return found


def lines() -> list[np.ndarray]:
    files = sorted(src_dir.glob("ligne*.wav"))
    return [read_wav(f)[0] for f in files]


def scene(name: str, gap: float, events: dict | None, overlap_every: int, fond: str | None, snr_fond: float,
          snr_souffle: float = 35.0) -> dict:
    speech_parts, ev_parts = [], []
    spans, ev_spans = [], []
    cursor = int(0.8 * SR)
    speech = np.zeros(int(400 * SR), np.float32)
    evt = np.zeros_like(speech)
    keys = [k for k in ESC_CLASSES if events and events.get(k)]
    for i, line in enumerate(lines()):
        line = line / max(np.max(np.abs(line)), 1e-6) * 0.5 * (0.7 if i % 3 == 1 else 1.0)  # voix plus faibles par moments
        speech[cursor:cursor + len(line)] += line
        spans.append((cursor, cursor + len(line)))
        if events and overlap_every and i % overlap_every == 2:  # un bruit pendant que quelqu'un parle
            k = keys[i % len(keys)]
            ev = events[k][i % len(events[k])]
            pos = cursor + len(line) // 3
            evt[pos:pos + len(ev)] += ev / max(np.max(np.abs(ev)), 1e-6) * 0.25
            ev_spans.append((pos, pos + len(ev), ESC_CLASSES[k], True))
        cursor += len(line)
        g = int(gap * SR)
        if events:
            k = keys[i % len(keys)]
            ev = events[k][(i // len(keys)) % len(events[k])]
            pos = cursor + (g - len(ev)) // 2
            evt[pos:pos + len(ev)] += ev / max(np.max(np.abs(ev)), 1e-6) * 0.45
            ev_spans.append((pos, pos + len(ev), ESC_CLASSES[k], False))
        cursor += g
    n = cursor + int(0.5 * SR)
    speech, evt = speech[:n], evt[:n]
    active = np.zeros(n, bool)
    for a, b in spans:
        active[a:b] = True
    s_rms = rms(speech[active])
    noise = pink(n) * s_rms / 10 ** (snr_souffle / 20)
    if fond == "ventilateur":
        noise += fan(n) * s_rms / 10 ** (snr_fond / 20)
    mix = speech + evt + noise
    peak = max(np.max(np.abs(mix)), 1e-6)
    if peak > 0.95:
        speech, evt, noise, mix = (v * 0.95 / peak for v in (speech, evt, noise, mix))
    path = out / f"scene-{name}.wav"
    write_wav(path, mix, SR)
    info = {"chemin": str(path), "duree": n / SR, "phrases": len(spans), "bruits": len(ev_spans)}
    report["scenes"][name] = info
    log(f"Scène {name} : {n / SR:.1f} s, {len(spans)} phrases, {len(ev_spans)} bruits ponctuels, fond={fond}")
    return {"name": name, "path": path, "speech": speech, "evt": evt, "noise": noise, "mix": mix,
            "spans": spans, "ev_spans": ev_spans, "active": active}


def regions(sc) -> dict[str, np.ndarray]:
    n = len(sc["mix"])
    ev_mask = np.zeros(n, bool)
    ev_gap = np.zeros(n, bool)
    ev_over = np.zeros(n, bool)
    for a, b, _, over in sc["ev_spans"]:
        ev_mask[max(0, a - 800):b + 800] = True
        (ev_over if over else ev_gap)[a:b] = True
    act = sc["active"]
    margin = np.convolve(act.astype(float), np.ones(SR // 5), mode="same") > 0
    return {"parole": act & ~ev_mask, "calme": ~margin & ~ev_mask, "bruit_seul": ev_gap & ~margin, "bruit_parole": ev_over}


def mesurer(sc, y: np.ndarray) -> dict:
    n = len(sc["mix"])
    m = {"longueur_ecart_ms": round((len(y) - n) / SR * 1000, 1)}
    y = y[:n] if len(y) >= n else np.concatenate([y, np.zeros(n - len(y), np.float32)])
    m["retard_ms"] = round(estimate_lag(sc["speech"][: SR * 20], y[: SR * 20], SR, 100) / SR * 1000, 2)
    r = regions(sc)
    p = r["parole"]
    m["si_sdr_parole_avant"] = round(float(si_sdr(sc["speech"][p], sc["mix"][p])), 2)
    m["si_sdr_parole_apres"] = round(float(si_sdr(sc["speech"][p], y[p])), 2)
    # par phrase (le nivellement du volume change lentement le gain : mesure phrase par phrase)
    av, ap = [], []
    for a0, b0 in sc["spans"]:
        q = p[a0:b0]
        if q.sum() > SR // 2:
            av.append(si_sdr(sc["speech"][a0:b0][q], sc["mix"][a0:b0][q]))
            ap.append(si_sdr(sc["speech"][a0:b0][q], y[a0:b0][q]))
    if av:
        m["si_sdr_phrases_avant"] = round(float(np.mean(av)), 2)
        m["si_sdr_phrases_apres"] = round(float(np.mean(ap)), 2)
    lvl_in, lvl_out = rms(sc["mix"][p]), rms(y[p])
    if r["calme"].sum() > SR // 2:
        m["fond_reduit_db"] = round((db(rms(sc["mix"][r["calme"]])) - db(lvl_in)) - (db(rms(y[r["calme"]])) - db(lvl_out)), 1)
    if r["bruit_seul"].sum() > SR // 4:
        m["bruits_ponctuels_reduits_db"] = round((db(rms(sc["mix"][r["bruit_seul"]])) - db(lvl_in))
                                                 - (db(rms(y[r["bruit_seul"]])) - db(lvl_out)), 1)
    if r["bruit_parole"].sum() > SR // 10:
        q = r["bruit_parole"]
        m["si_sdr_parole_sous_bruit_avant"] = round(float(si_sdr(sc["speech"][q], sc["mix"][q])), 2)
        m["si_sdr_parole_sous_bruit_apres"] = round(float(si_sdr(sc["speech"][q], y[q])), 2)
    return m


def detection(sc, a) -> dict:
    """Pour chaque bruit inséré : la catégorie attendue est-elle reconnue (probabilité CED) ?"""
    if len(a.ev_temps) == 0:
        return {}
    seuil = parametres(Reglages()).seuil
    res: dict[str, list[float]] = {}
    for s, e, cat, over in sc["ev_spans"]:
        if over:
            continue
        t0, t1 = s / SR, e / SR
        sel = (a.ev_temps >= t0 - 0.5) & (a.ev_temps <= t1 + 0.5)
        p = float(a.ev_probs[sel, CATEGORIES.index(cat)].max()) if sel.any() else 0.0
        res.setdefault(cat, []).append(p)
    out = {c: {"reconnus": int(sum(v >= seuil for v in ps)), "total": len(ps), "proba_moyenne": round(float(np.mean(ps)), 2)}
           for c, ps in res.items()}
    tot = sum(v["total"] for v in out.values())
    out["_ensemble"] = {"reconnus": sum(v["reconnus"] for v in out.values()), "total": tot}
    # fausses alertes : catégories ponctuelles reconnues pendant la parole seule
    speech_only = np.zeros(len(a.ev_temps), bool)
    act = sc["active"]
    for i, t in enumerate(a.ev_temps):
        a0, b0 = int((t - 0.5) * SR), int((t + 0.5) * SR)
        near_ev = any(not (b0 < s or a0 > e) for s, e, _, _ in sc["ev_spans"])
        speech_only[i] = act[max(0, a0):b0].mean() > 0.6 and not near_ev
    if speech_only.any():
        cols = [CATEGORIES.index(c) for c in ("toux", "eternuement", "raclement", "clavier", "parasites")]
        out["_fausses_alertes_parole"] = round(float((a.ev_probs[speech_only][:, cols].max(axis=1) >= seuil).mean()), 3)
    return out


def essai(sc, a, label: str, r: Reglages) -> dict | None:
    target = out / f"{sc['name']}-{label}.wav"
    try:
        rendu = rendre(str(sc["path"]), r, a, target)
    except Exception as exc:
        log(f"  {label:<28} ÉCHEC : {exc!r}")
        report["essais"].append({"scene": sc["name"], "essai": label, "erreur": repr(exc)})
        return None
    y = load16(target)
    m = mesurer(sc, y)
    m.update({"scene": sc["name"], "essai": label, "moteur": rendu.moteur, "rtf": round(rendu.secondes / rendu.duree, 3),
              "secondes": round(rendu.secondes, 1), "retard_moteur_compense_ms": round(rendu.retard_ms, 2), "note": rendu.note})
    report["essais"].append(m)
    keys = ("si_sdr_phrases_avant", "si_sdr_phrases_apres", "fond_reduit_db", "bruits_ponctuels_reduits_db",
            "si_sdr_parole_sous_bruit_apres", "retard_ms", "longueur_ecart_ms", "rtf")
    log(f"  {label:<28} " + "  ".join(f"{k}={m[k]}" for k in keys if k in m))
    return m


def spectrogrammes(sc, labels: list[str]) -> None:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return
    files = [("original (bruité)", sc["path"])] + [(l, out / f"{sc['name']}-{l}.wav") for l in labels]
    files = [(l, f) for l, f in files if Path(f).exists()]
    fig, axes = plt.subplots(len(files), 1, figsize=(14, 2.2 * len(files)), sharex=True)
    for ax, (lab, f) in zip(np.atleast_1d(axes), files):
        x = load16(Path(f))[: SR * 40]
        ax.specgram(x, NFFT=512, Fs=SR, noverlap=384, cmap="magma", vmin=-120, vmax=-20)
        ax.set_ylabel(lab, fontsize=8)
        ax.set_ylim(0, 8000)
    plt.tight_layout()
    plt.savefig(out / f"spectro-{sc['name']}.png", dpi=80)
    plt.close(fig)


# ---------------------------------------------------------------- déroulement

log(f"Modules : {json.dumps(modeles.resume(), ensure_ascii=False)}")
events = esc_events()
log("Bruits ESC-50 chargés : " + ", ".join(f"{k}={len(v)}" for k, v in events.items()))

scenes = [
    scene("fond", 0.7, None, 0, "ventilateur", 6.0, 30.0),
    scene("ponctuels", 1.8, events, 4, None, 0, 32.0),
    scene("mixte", 1.6, events, 4, "ventilateur", 12.0, 30.0),
]
dispo = [m for m in ("deepfilternet3", "dpdfnet") if modeles.utilisable(m)] + ["classique"]
report["moteurs_disponibles"] = dispo
for sc in scenes:
    t = time.monotonic()
    a = analyser(str(sc["path"]))
    report["scenes"][sc["name"]]["analyse_s"] = round(time.monotonic() - t, 1)
    report["scenes"][sc["name"]]["detection"] = detection(sc, a)
    log(f"Scène {sc['name']} — analyse en {time.monotonic() - t:.1f} s ; détection : "
        f"{json.dumps(report['scenes'][sc['name']]['detection'], ensure_ascii=False)}")
    for mot in dispo:
        r = Reglages(mode="perso", moteur=mot)
        essai(sc, a, f"{mot}-equilibre", r)
    best = dispo[0]
    for preset in ("leger", "intensif"):
        r = Reglages(mode="perso", moteur=best)
        r.appliquer_preset(preset)
        essai(sc, a, f"{best}-{preset}", r)
    r = Reglages(mode="perso", moteur=best)
    r.preserver_voix = False
    r.appliquer_preset("intensif")
    essai(sc, a, f"{best}-intensif-sans-protection", r)
    r = Reglages(mode="perso", moteur=best, normaliser=False)
    essai(sc, a, f"{best}-equilibre-sans-normalisation", r)
    r = Reglages(mode="perso", fond=False, normaliser=False)
    essai(sc, a, "ponctuels-seulement", r)
    spectrogrammes(sc, [f"{m}-equilibre" for m in dispo] + [f"{best}-intensif"])


def mots(text: str) -> list[str]:
    import re

    return re.findall(r"[a-z0-9']+", text.lower())


def wer(ref: list[str], hyp: list[str]) -> float:
    d = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        prev, d[0] = d[0], i
        for j, h in enumerate(hyp, 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (r != h))
            prev, d[j] = d[j], cur
    return d[len(hyp)] / max(len(ref), 1)


# Transcription et séparation des voix : sur l'original bruité ou sur l'audio nettoyé ?
lines_text = [l[1] for l in json.loads(Path("ci/dialogue.json").read_text(encoding="utf-8"))["lines"]]
speakers_truth = [l[0] for l in json.loads(Path("ci/dialogue.json").read_text(encoding="utf-8"))["lines"]]
mix = next(s for s in scenes if s["name"] == "mixte")
ref_words = mots(" ".join(lines_text))
report["transcription"] = []
for label, path in [("original bruité", mix["path"])] + [(f"nettoyé {m}", out / f"mixte-{m}-equilibre.wav") for m in dispo]:
    if not Path(path).exists():
        continue
    t = time.monotonic()
    project = engine.run(engine.Job(str(path), engine.Settings(language="en", quality="rapide", num_speakers=2)),
                         lambda *_: None)
    hyp = mots(" ".join(t_.text for t_ in project.turns))
    w = wer(ref_words, hyp)
    # attribution des intervenants : chaque mot -> phrase de vérité correspondante
    ok = tot = 0
    best = 0.0
    ids = project.speaker_ids()
    import itertools

    for perm in itertools.permutations(ids, min(2, len(ids))):
        mapping = dict(zip(perm, "AB"))
        ok = tot = 0
        for tr in project.turns:
            for wd in tr.words:
                c = (wd.start + wd.end) / 2 * SR
                for i, (a0, b0) in enumerate(mix["spans"]):
                    if a0 - 0.3 * SR <= c <= b0 + 0.3 * SR:
                        tot += 1
                        ok += mapping.get(tr.speaker) == speakers_truth[i]
                        break
        if tot:
            best = max(best, ok / tot)
    entry = {"audio": label, "taux_erreur_mots": round(w, 3), "intervenants_trouves": len(ids),
             "mots_bien_attribues": round(best, 3), "secondes": round(time.monotonic() - t, 1)}
    report["transcription"].append(entry)
    log(f"Transcription ({label}) : {json.dumps(entry, ensure_ascii=False)}")


# Enregistrement long (45 min) : temps et mémoire maximale.
def peak_memory_mb() -> float | None:
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetCurrentProcess.restype = wintypes.HANDLE

    class PMC(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t)]

    pmc = PMC()
    pmc.cb = ctypes.sizeof(PMC)
    k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
    k32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
    if not k32.K32GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
        return None
    return round(pmc.PeakWorkingSetSize / 1e6, 1)


long_path = out / "long.wav"
reps = int(np.ceil(45 * 60 / len(mix["mix"]) * SR))
write_wav(long_path, np.tile(mix["mix"], reps)[: 45 * 60 * SR], SR)
del scenes
mem0 = peak_memory_mb()
t = time.monotonic()
a = analyser(str(long_path))
t_an = time.monotonic() - t
t = time.monotonic()
rendu = rendre(str(long_path), Reglages(mode="perso", moteur=dispo[0]), a, out / "long-nettoye.wav")
t_re = time.monotonic() - t
y_len = sum(len(b) for b in iter_audio(str(out / "long-nettoye.wav"), SR))
report["long"] = {"duree_min": 45, "analyse_s": round(t_an, 1), "nettoyage_s": round(t_re, 1), "moteur": rendu.moteur,
                  "longueur_ecart_ms": round((y_len - 45 * 60 * SR) / SR * 1000, 1),
                  "memoire_max_mo_avant": mem0, "memoire_max_mo_apres": peak_memory_mb()}
log(f"Enregistrement long : {report['long']}")

# Annulation pendant un long nettoyage : arrêt rapide, aucun fichier laissé.
target = out / "annule.wav"
stop = threading.Event()
threading.Timer(3.0, stop.set).start()
t = time.monotonic()
try:
    rendre(str(long_path), Reglages(mode="perso", moteur=dispo[0]), a, target, cancel=stop.is_set)
    annule = False
except engine.Cancelled:
    annule = True
reste = [p.name for p in out.glob("annule.wav*")]
report["annulation"] = {"annule": annule, "arret_apres_demande_s": round(time.monotonic() - t - 3.0, 2), "fichiers_restants": reste}
log(f"Annulation : {report['annulation']}")
(out / "long.wav").unlink(missing_ok=True)
(out / "long-nettoye.wav").unlink(missing_ok=True)

(out / "rapport.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
log("Banc d'essai terminé.")
