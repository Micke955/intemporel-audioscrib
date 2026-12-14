"""Essai sur un vrai enregistrement (fourni chiffré) : transcription, intervenants, mots à
vérifier, orthographe, nettoyage et repérage d'une toux. Les résultats sont chiffrés ensuite.

Usage : python ci/essai_reel.py AUDIO DOSSIER_SORTIE
"""
from __future__ import annotations

import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, ".")
from verbatim import engine  # noqa: E402
from verbatim.exporters import EXPORTERS  # noqa: E402
from verbatim.model import format_time, mots_douteux  # noqa: E402

audio, out = sys.argv[1], Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
rapport = out / "rapport.txt"


def log(msg: str) -> None:
    print(msg, flush=True)
    with open(rapport, "a", encoding="utf-8") as f:
        f.write(msg + "\n")


def progress(text, value):
    if value in (0.0, 1.0) or value < 0:
        print(text, flush=True)


def resume(project, titre: str) -> None:
    n_mots = sum(len(t.words) for t in project.turns)
    douteux = [(t, a, b, w) for t in project.turns for a, b, w in mots_douteux(t)]
    log(f"\n=== {titre} ===")
    log(f"{len(project.turns)} répliques, {len(project.speaker_ids())} intervenant(s), {n_mots} mots, "
        f"{len(douteux)} mots à vérifier ({100 * len(douteux) / max(n_mots, 1):.1f} %)")
    for sid in project.speaker_ids():
        dur = sum(t.end - t.start for t in project.turns if t.speaker == sid)
        log(f"  {project.speaker_name(sid)} : {sum(1 for t in project.turns if t.speaker == sid)} répliques, {dur / 60:.1f} min")
    return douteux


t0 = time.monotonic()
duree = engine.load_audio(audio).shape[0] / engine.SAMPLE_RATE
log(f"Enregistrement : {duree / 60:.1f} min")

# 1. Transcription complète comme dans le logiciel (qualité par défaut, nombre de personnes automatique)
job = engine.Job(audio, engine.Settings(language="fr", quality=engine.DEFAULT_QUALITY, num_speakers=0))
t = time.monotonic()
project = engine.run(job, progress)
log(f"Transcription ({engine.DEFAULT_QUALITY}, automatique) en {(time.monotonic() - t) / 60:.1f} min "
    f"(temps réel × {(time.monotonic() - t) / duree:.2f})")
project.save(out / "transcription.scrib")
EXPORTERS[".txt"][1](project, out / "transcription.txt")
douteux = resume(project, "Résultat automatique")

log("\n--- Passage 9:05 → 9:40 (changement de personne « Ma famille, elle était ») ---")
for tr in project.turns:
    if tr.end >= 545 and tr.start <= 580:
        log(f"[{format_time(tr.start)}] {project.speaker_name(tr.speaker)} : {tr.text}")

log("\n--- Mots à vérifier (50 premiers) ---")
for tr, a, b, w in douteux[:50]:
    if w is not None:
        log(f"  {format_time(w.start)}  « {tr.text[a:b]} »  confiance {w.prob:.2f}")
probs = [w.prob for tr in project.turns for w in tr.words]
for seuil in (0.3, 0.4, 0.5, 0.6):
    log(f"  mots sous {seuil:.1f} : {sum(p < seuil for p in probs)}")

# 1 bis. Même séparation avec la vérification des phrases en tête / fin de réplique
import os  # noqa: E402

os.environ["VERBATIM_TETES"] = "1"
os.environ["VERBATIM_TETES_JOURNAL"] = "1"
p_t = engine.run(engine.Job(audio, engine.Settings(language="fr", num_speakers=0), project=project), progress)
os.environ["VERBATIM_TETES"] = "0"
os.environ["VERBATIM_TETES_JOURNAL"] = "0"
p_t.save(out / "transcription-tetes.scrib")
resume(p_t, "Avec vérification des phrases en tête de réplique")
for tr in p_t.turns:
    log(f"[{format_time(tr.start)}] {p_t.speaker_name(tr.speaker)} : {tr.text[:90]}")

# 2. Avec deux personnes imposées (séparation seulement)
if len(project.speaker_ids()) != 2:
    job2 = engine.Job(audio, engine.Settings(language="fr", num_speakers=2), project=project)
    p2 = engine.run(job2, progress)
    p2.save(out / "transcription-2-personnes.scrib")
    resume(p2, "Avec 2 personnes imposées")
    for tr in p2.turns:
        if tr.end >= 545 and tr.start <= 580:
            log(f"[{format_time(tr.start)}] {p2.speaker_name(tr.speaker)} : {tr.text}")

# 3. Orthographe : mots signalés (pour régler les fausses alertes)
from verbatim.orthographe import instance  # noqa: E402

o = instance()
if o:
    exclude = {w.lower() for sid in project.speaker_ids() for w in project.speaker_name(sid).split()}
    fautes = Counter()
    for tr in project.turns:
        for a, b in o.fautes(tr.text, exclude):
            fautes[tr.text[a:b].lower()] += 1
    log(f"\n--- Orthographe : {sum(fautes.values())} mots soulignés en rouge ({len(fautes)} différents) ---")
    log("  " + ", ".join(f"{m} ×{n}" for m, n in fautes.most_common(60)))

# 4. Nettoyage : analyse, réglages automatiques, rendu, toux vers 9:35
from verbatim.nettoyage import modeles  # noqa: E402
from verbatim.nettoyage.analyse import CATEGORIES, analyser  # noqa: E402
from verbatim.nettoyage.flux import WavWriter, iter_audio  # noqa: E402
from verbatim.nettoyage.manuel import appliquer_zones, reperer_bruits, texte_temps  # noqa: E402
from verbatim.nettoyage.pipeline import Reglages, choix_automatique, rendre  # noqa: E402

for mid in modeles.MODULES:
    if modeles.disponible_ici(mid):
        modeles.installer(mid, progress)
t = time.monotonic()
a = analyser(audio)
log(f"\n=== Nettoyage ===\nAnalyse en {time.monotonic() - t:.0f} s ; rapport parole/bruit {a.rapport_signal_bruit():.0f} dB")
r, texte = choix_automatique(a, Reglages())
log("Mode automatique : " + texte)
j = CATEGORIES.index("toux")
toux = [(float(tt), float(p)) for tt, p in zip(a.ev_temps, a.ev_probs[:, j]) if p >= 0.2]
log("Toux reconnues par CED (≥ 0,2) : " + ", ".join(f"{texte_temps(tt)} ({p:.2f})" for tt, p in toux[:30]))
t = time.monotonic()
rendu = rendre(audio, r, a, out / "nettoye-complet.wav", progress=progress)
log(f"Rendu {rendu.moteur} en {time.monotonic() - t:.0f} s")
zones = reperer_bruits(audio, 574.0, 578.0)
log("Repérage manuel 9:34 → 9:38 : " + ", ".join(f"{texte_temps(x)} → {texte_temps(y)}" for x, y in zones))


def extrait(src, dst, a0=568.0, d=16.0):
    w = WavWriter(dst, 48000)
    for blk in iter_audio(src, 48000, a0, d):
        w.write(blk)
    w.close()


extrait(audio, out / "extrait-9m28-original.wav")
extrait(str(out / "nettoye-complet.wav"), out / "extrait-9m28-nettoye-auto.wav")
if zones:
    appliquer_zones(str(out / "nettoye-complet.wav"), out / "nettoye-toux.wav", zones)
    extrait(str(out / "nettoye-toux.wav"), out / "extrait-9m28-nettoye-et-toux-baissee.wav")
    (out / "nettoye-toux.wav").unlink()
(out / "nettoye-complet.wav").unlink()
log(f"\nDurée totale de l'essai : {(time.monotonic() - t0) / 60:.1f} min")
journal = engine.data_dir() / "journal.txt"
if journal.exists():
    lines = [l for l in journal.read_text(encoding="utf-8", errors="replace").splitlines()
             if re.search(r"recalés|personne\(s\)|intervenant|Nettoyage|Ajustement", l)]
    log("\n--- Journal ---\n" + "\n".join(lines[-30:]))
