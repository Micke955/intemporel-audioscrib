"""Essai du moteur de musique (ACE-Step 1.5) sur la machine d'essai Windows (sans carte graphique) :
installation complète comme chez l'utilisateur, puis création de quelques musiques courtes."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from verbatim import musique_ia as MI  # noqa: E402

out = Path(sys.argv[1] if len(sys.argv) > 1 else "ci/out/musique")
out.mkdir(parents=True, exist_ok=True)
rapport = {"uv": str(MI.uv_exe())}
dernier = {"t": 0.0}


def progress(texte, v):
    now = time.time()
    if now - dernier["t"] > 20 or v >= 0.999:
        print(f"[{time.strftime('%H:%M:%S')}] {texte} {'' if v < 0 else f'{v * 100:.0f} %'}", flush=True)
        dernier["t"] = now


t0 = time.time()
try:
    MI.installer(progress)
    rapport["installation_s"] = round(time.time() - t0)
    rapport["installe"] = MI.installe()
except Exception as exc:
    rapport["installation_erreur"] = repr(exc)
    rapport["installation_s"] = round(time.time() - t0)

taille = 0
for p in MI.dossier().rglob("*"):
    try:
        if p.is_file():
            taille += p.stat().st_size
    except OSError:
        pass
rapport["taille_go"] = round(taille / 1e9, 2)

import os  # noqa: E402

COMPLET = os.environ.get("MUSIQUE_COMPLET") == "1"
essais = [("piano", MI.STYLES["Piano doux et nostalgique"], 45), ("accordeon", MI.STYLES["Accordéon, bal d'autrefois"], 45),
          ("guitare", MI.STYLES["Guitare acoustique chaleureuse"], 45)]
rapport["complet"] = COMPLET
rapport["essais"] = []
if rapport.get("installe"):
    for nom, desc, duree in essais:
        t1 = time.time()
        try:
            fin = MI.creer(desc, duree, out / f"{'ace-xl' if COMPLET else 'ace'}-{nom}.wav", progress, graine=42,
                           complet=COMPLET)
            rapport["essais"].append({"nom": nom, "ok": True, "duree_demandee": duree,
                                      "temps_total_s": round(time.time() - t1), **fin})
        except Exception as exc:
            rapport["essais"].append({"nom": nom, "ok": False, "erreur": repr(exc), "temps_total_s": round(time.time() - t1)})
(out / "rapport.json").write_text(json.dumps(rapport, indent=1, ensure_ascii=False), encoding="utf-8")
print(json.dumps(rapport, indent=1, ensure_ascii=False))
