"""Programme lancé dans l'environnement d'ACE-Step 1.5 (pas dans le logiciel lui-même) :

    python worker.py telecharger --ckpt DOSSIER
    python worker.py generer --ckpt DOSSIER --params '{"caption": ..., "duree": 60, "graine": -1}' --sortie f.wav

Il écrit une ligne JSON par étape sur la sortie standard : {"etape": "...", "v": 0.42} et, à la fin,
{"fini": "chemin.wav"} ou {"erreur": "..."}. Tout tourne sur cet ordinateur : rien n'est envoyé."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
import traceback
from pathlib import Path

DEPOT = "ACE-Step/Ace-Step1.5"
# seulement ce qu'il faut pour une musique instrumentale (sans le modèle de langage des paroles)
COMPOSANTS = ("acestep-v15-turbo", "vae", "Qwen3-Embedding-0.6B")


def dire(**k):
    print(json.dumps(k, ensure_ascii=False), flush=True)


def telecharger(ckpt: Path) -> None:
    from huggingface_hub import HfApi, hf_hub_download

    ckpt.mkdir(parents=True, exist_ok=True)
    api = HfApi()
    fichiers = [f for f in api.list_repo_tree(DEPOT, recursive=True)
                if getattr(f, "size", None) is not None and f.path.split("/")[0] in COMPOSANTS]
    total = sum(f.size for f in fichiers) or 1
    fait = 0
    for f in fichiers:
        dest = ckpt / f.path
        if not (dest.exists() and dest.stat().st_size == f.size):
            dire(etape=f"Téléchargement du modèle de musique ({total / 1e9:.1f} Go, une seule fois)", v=fait / total)
            hf_hub_download(DEPOT, f.path, local_dir=str(ckpt))
        fait += f.size
        dire(etape=f"Téléchargement du modèle de musique ({total / 1e9:.1f} Go, une seule fois)", v=fait / total)
    (ckpt / ".complet").write_text("ok", encoding="utf-8")
    dire(fini=str(ckpt))


def generer(ckpt: Path, params: dict, sortie: Path) -> None:
    os.environ["ACESTEP_CHECKPOINTS_DIR"] = str(ckpt)
    import torch

    import acestep.model_downloader as md

    complet = bool(params.get("complet"))      # grand modèle XL + « compositeur » (modèle de langage)
    dit_nom = params.get("dit") or ("acestep-v15-xl-turbo" if complet else "acestep-v15-turbo")
    if not complet:
        # le modèle de langage n'est pas utile en mode léger
        md.MAIN_MODEL_COMPONENTS[:] = [c for c in md.MAIN_MODEL_COMPONENTS if c in COMPOSANTS]
    from acestep.handler import AceStepHandler
    from acestep.inference import GenerationConfig, GenerationParams, generate_music
    from acestep.llm_inference import LLMHandler

    cuda = torch.cuda.is_available()
    memoire = torch.cuda.get_device_properties(0).total_memory / 1e9 if cuda else 0.0
    nom = torch.cuda.get_device_name(0) if cuda else "processeur"
    dire(etape=f"Chargement du modèle ({nom})…", v=-1, carte=nom, memoire=round(memoire, 1))
    t0 = time.time()
    dit = AceStepHandler()
    msg, ok = dit.initialize_service(project_root=str(ckpt.parent), config_path=dit_nom,
                                     device="cuda" if cuda else "cpu",
                                     offload_to_cpu=bool(cuda and memoire < 10))
    if not ok:
        raise RuntimeError(msg)
    llm = LLMHandler()
    if complet:
        dire(etape="Chargement du compositeur…", v=-1)
        msg, ok = llm.initialize(checkpoint_dir=str(ckpt), lm_model_path=params.get("lm") or "acestep-5Hz-lm-1.7B",
                                 backend="pt", device="cuda" if cuda else "cpu", offload_to_cpu=bool(cuda and memoire < 16))
        if not ok:
            raise RuntimeError(msg)
    dire(etape="Modèle chargé", v=0.05, chargement=round(time.time() - t0, 1))

    def progression(v, desc=None, **_):
        try:
            dire(etape="Composition de la musique…", v=round(0.05 + 0.95 * float(v), 3))
        except Exception:
            pass

    gp = GenerationParams(caption=params["caption"][:500], instrumental=True, lyrics="[Instrumental]",
                          duration=float(params.get("duree", 60)), thinking=complet,
                          seed=int(params.get("graine", -1)), inference_steps=int(params.get("etapes", 8)))
    if params.get("bpm"):
        gp.bpm = int(params["bpm"])
    graine = int(params.get("graine", -1))
    config = GenerationConfig(batch_size=1, audio_format="wav", use_random_seed=graine < 0,
                              seeds=[graine] if graine >= 0 else None)
    tmp = sortie.parent / (sortie.stem + "-tmp")
    tmp.mkdir(parents=True, exist_ok=True)
    t1 = time.time()
    res = generate_music(dit, llm, gp, config, save_dir=str(tmp), progress=progression)
    if not res.success or not res.audios:
        raise RuntimeError(res.error or "aucune musique produite")
    src = Path(res.audios[0]["path"])
    shutil.move(str(src), str(sortie))
    shutil.rmtree(tmp, ignore_errors=True)
    dire(fini=str(sortie), duree_calcul=round(time.time() - t1, 1), carte=nom)


def main() -> int:
    a = argparse.ArgumentParser()
    a.add_argument("commande", choices=["telecharger", "generer"])
    a.add_argument("--ckpt", required=True)
    a.add_argument("--params", default="{}")
    a.add_argument("--sortie", default="")
    args = a.parse_args()
    try:
        if args.commande == "telecharger":
            telecharger(Path(args.ckpt))
        else:
            generer(Path(args.ckpt), json.loads(args.params), Path(args.sortie))
        return 0
    except Exception as exc:  # message lisible pour le logiciel, détail dans la sortie d'erreur
        traceback.print_exc()
        dire(erreur=f"{exc.__class__.__name__}: {exc}"[:600])
        return 1


if __name__ == "__main__":
    sys.exit(main())
