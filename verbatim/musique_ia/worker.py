"""Programme lancé dans l'environnement de Stable Audio 3 (pas dans le logiciel lui-même) :

    python worker.py telecharger --modele medium
    python worker.py generer --modele medium --params '{"prompt": ..., "duree": 60, "graine": -1}' --sortie f.wav

Il écrit une ligne JSON par étape sur la sortie standard : {"etape": "...", "v": 0.42} et, à la fin,
{"fini": "..."} ou {"erreur": "..."}. La clé Hugging Face (HF_TOKEN) ne sert qu'au téléchargement ;
ensuite tout tourne hors ligne sur cet ordinateur."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from pathlib import Path

DEPOTS = {"medium": "stabilityai/stable-audio-3-medium", "small-music": "stabilityai/stable-audio-3-small-music"}
DUREE_MAX = {"medium": 380.0, "small-music": 120.0}


def dire(**k):
    print(json.dumps(k, ensure_ascii=False), flush=True)


def telecharger(modele: str) -> None:
    from huggingface_hub import HfApi, hf_hub_download

    depot = DEPOTS[modele]
    api = HfApi()
    fichiers = [f for f in api.list_repo_tree(depot, recursive=True) if getattr(f, "size", None) is not None]
    total = sum(f.size for f in fichiers) or 1
    fait = 0
    texte = f"Téléchargement du modèle de musique ({total / 1e9:.1f} Go, une seule fois)"
    for f in fichiers:
        dire(etape=texte, v=fait / total)
        hf_hub_download(depot, f.path)          # dans le cache de HF_HOME : retrouvé hors ligne ensuite
        fait += f.size
    dire(etape=texte, v=1.0)
    _sans_doublon(depot)
    import torch

    dire(fini=depot, cuda=torch.cuda.is_available(),
         carte=torch.cuda.get_device_name(0) if torch.cuda.is_available() else "processeur")


def _sans_doublon(depot: str) -> None:
    """Sous Windows sans liens symboliques, le cache Hugging Face garde chaque fichier en double
    (blobs + snapshots) : on supprime les blobs, les copies des snapshots suffisent hors ligne."""
    import shutil

    from huggingface_hub import constants

    racine = Path(constants.HF_HUB_CACHE) / ("models--" + depot.replace("/", "--"))
    snaps = [f for f in (racine / "snapshots").rglob("*") if f.is_file() or f.is_symlink()]
    if snaps and not any(f.is_symlink() for f in snaps):
        shutil.rmtree(racine / "blobs", ignore_errors=True)


def generer(modele: str, params: dict, sortie: Path) -> None:
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    import numpy as np
    import soundfile as sf
    import torch

    from stable_audio_3 import StableAudioModel

    cuda = torch.cuda.is_available() and params.get("appareil", "auto") != "cpu"
    nom = torch.cuda.get_device_name(0) if cuda else "processeur"
    demi = False
    if cuda:
        # Les cartes NVIDIA d'avant 2018 (GTX 10xx et plus anciennes, capacité < 7.0) ne
        # calculent pas correctement en demi-précision : on reste en float32.
        majeur, mineur = torch.cuda.get_device_capability(0)
        demi = majeur >= 7 and params.get("precision") != "float32"
        nom += f" (capacité {majeur}.{mineur}, {'float16' if demi else 'float32'})"
    dire(etape=f"Chargement du modèle ({nom})…", v=-1)
    t0 = time.time()
    model = StableAudioModel.from_pretrained(modele, device="cuda" if cuda else "cpu", model_half=demi)
    dire(etape="Composition de la musique…", v=-1, chargement=round(time.time() - t0, 1))
    duree = max(5.0, min(DUREE_MAX[modele], float(params.get("duree", 60))))
    graine = int(params.get("graine", -1))
    t1 = time.time()
    kwargs = {"prompt": params["prompt"][:500], "duration": duree, "seed": graine}
    if params.get("negatif"):
        kwargs["negative_prompt"] = params["negatif"]
    if params.get("etapes"):
        kwargs["steps"] = int(params["etapes"])
    audio = model.generate(**kwargs)
    x = audio[0].detach().float().cpu().numpy().T          # (échantillons, canaux)
    pic = float(np.abs(x).max()) if x.size else 0.0
    if pic > 0.99:
        x = x * (0.98 / pic)
    sortie.parent.mkdir(parents=True, exist_ok=True)
    tmp = sortie.with_name(sortie.name + ".part.wav")
    sf.write(str(tmp), x, int(model.model.sample_rate), subtype="PCM_16")
    os.replace(tmp, sortie)
    dire(fini=str(sortie), duree_calcul=round(time.time() - t1, 1), carte=nom, modele=modele)


def main() -> int:
    a = argparse.ArgumentParser()
    a.add_argument("commande", choices=["telecharger", "generer"])
    a.add_argument("--modele", default="medium", choices=list(DEPOTS))
    a.add_argument("--params", default="{}")
    a.add_argument("--sortie", default="")
    args = a.parse_args()
    try:
        if args.commande == "telecharger":
            telecharger(args.modele)
        else:
            generer(args.modele, json.loads(args.params), Path(args.sortie))
        return 0
    except Exception as exc:  # message lisible pour le logiciel, détail dans la sortie d'erreur
        traceback.print_exc()
        msg = f"{exc.__class__.__name__}: {exc}"
        if "401" in msg or "403" in msg or "gated" in msg.lower():
            msg = ("Accès refusé par Hugging Face : vérifie ta clé d'accès et que tu as bien accepté la licence "
                   "du modèle sur sa page.")
        dire(erreur=msg[:600])
        return 1


if __name__ == "__main__":
    sys.exit(main())
