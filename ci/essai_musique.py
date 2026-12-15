"""Essai du moteur de musique (Stable Audio 3) sur la machine d'essai Windows : installation complète
comme chez l'utilisateur (modèle choisi par MUSIQUE_MODELE), puis création de quelques musiques."""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from verbatim import musique_ia as MI  # noqa: E402

out = Path(sys.argv[1] if len(sys.argv) > 1 else "ci/out/musique")
out.mkdir(parents=True, exist_ok=True)
modele = os.environ.get("MUSIQUE_MODELE") or MI.modele_conseille()
rapport = {"uv": str(MI.uv_exe()), "modele": modele, "cle": bool(MI.cle())}
dernier = {"t": 0.0}


def progress(texte, v):
    now = time.time()
    if now - dernier["t"] > 20 or v >= 0.999:
        print(f"[{time.strftime('%H:%M:%S')}] {texte} {'' if v < 0 else f'{v * 100:.0f} %'}", flush=True)
        dernier["t"] = now


t0 = time.time()
try:
    MI.installer(progress, modele_choisi=modele)
    rapport["installation_s"] = round(time.time() - t0)
    rapport["installe"] = MI.installe()
    rapport["etat"] = MI.etat()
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
detail = {}
for p in MI.dossier().rglob("*"):
    try:
        if p.is_file():
            rel = p.relative_to(MI.dossier()).parts
            cle_d = "/".join(rel[:3]) if rel[0] in ("sa3", "huggingface") else rel[0]
            detail[cle_d] = detail.get(cle_d, 0) + p.stat().st_size
    except (OSError, ValueError):
        pass
rapport["detail_go"] = {k: round(v / 1e9, 2) for k, v in sorted(detail.items(), key=lambda x: -x[1])[:15]}
rapport["essais"] = []
if rapport.get("installe"):
    for nom, cle_style in (("piano", "Piano doux et nostalgique"), ("cordes", "Cordes émouvantes")):
        t1 = time.time()
        try:
            fin = MI.creer(MI.STYLES[cle_style], 30, out / f"app-{modele}-{nom}.wav", progress, graine=7)
            rapport["essais"].append({"nom": nom, "ok": True, "temps_total_s": round(time.time() - t1), **fin})
        except Exception as exc:
            rapport["essais"].append({"nom": nom, "ok": False, "erreur": repr(exc), "temps_total_s": round(time.time() - t1)})
(out / "rapport.json").write_text(json.dumps(rapport, indent=1, ensure_ascii=False), encoding="utf-8")
print(json.dumps(rapport, indent=1, ensure_ascii=False))
