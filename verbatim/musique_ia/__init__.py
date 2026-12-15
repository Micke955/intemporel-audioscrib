"""Création de musique de fond par IA, sur cet ordinateur (ACE-Step 1.5, licence MIT).

Le moteur est un module facultatif : à la première utilisation, le logiciel installe dans son
dossier de données un environnement Python séparé (uv, PyTorch pour cartes NVIDIA, ACE-Step) puis
le modèle (environ 5 Go). Ensuite tout fonctionne hors ligne. Le logiciel lance ``worker.py``
dans cet environnement et lit sa progression ligne par ligne.

Rien n'est envoyé sur Internet : seule la description de la musique est utilisée, en local."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ACE_COMMIT = "2e59c9d00d62c86ddb3d3b779203a20663f001f7"
ACE_URL = f"https://codeload.github.com/ace-step/ACE-Step-1.5/zip/{ACE_COMMIT}"
TAILLE_ESTIMEE_GO = 13
LICENCE = "MIT (code et modèle), entraîné sur des musiques libres de droits selon ses auteurs"

STYLES = {
    "Piano doux et nostalgique": "soft nostalgic solo piano, slow tempo, gentle, warm, emotional, calm background music",
    "Guitare acoustique chaleureuse": "warm acoustic guitar fingerpicking, gentle, folk, calm, intimate background music",
    "Cordes émouvantes": "emotional string ensemble, cello and violins, slow, cinematic, tender, background score",
    "Ambiance calme": "ambient calm pads, soft textures, peaceful, slow evolving, relaxing background",
    "Accordéon, bal d'autrefois": "french musette accordion waltz, nostalgic, old-fashioned, gentle, instrumental",
    "Jazz feutré": "soft jazz trio, brushed drums, upright bass, mellow piano, relaxed, late night, instrumental",
    "Boîte à musique": "music box lullaby, delicate, tender, childhood memories, slow, instrumental",
}


def dossier() -> Path:
    from ..engine import models_dir

    d = models_dir() / "musique"
    d.mkdir(parents=True, exist_ok=True)
    return d


def ace_dir() -> Path:
    return dossier() / "ace"


def ckpt_dir() -> Path:
    return dossier() / "checkpoints"


def python_env() -> Path:
    v = ace_dir() / ".venv"
    return v / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def worker_path() -> Path:
    return dossier() / "worker.py"


def installe() -> bool:
    return (dossier() / ".complet").exists() and python_env().exists() and (ckpt_dir() / ".complet").exists()


def uv_exe() -> Path | None:
    """uv est livré avec le logiciel (dossier du programme), sinon cherché sur l'ordinateur."""
    noms = ["uv.exe", "uv"]
    bases = []
    if getattr(sys, "frozen", False):
        bases.append(Path(sys.executable).parent)
        if hasattr(sys, "_MEIPASS"):
            bases.append(Path(sys._MEIPASS))
    bases.append(Path(__file__).resolve().parent)
    for b in bases:
        for n in noms:
            if (b / n).exists():
                return b / n
    found = shutil.which("uv")
    if found:
        return Path(found)
    try:  # paquet Python « uv » (pour les essais)
        import uv  # type: ignore

        return Path(uv.find_uv_bin())
    except Exception:
        return None


def _env() -> dict:
    env = dict(os.environ)
    d = dossier()
    env.update({
        "UV_PYTHON_INSTALL_DIR": str(d / "python"),
        "UV_CACHE_DIR": str(d / "cache-uv"),
        "UV_LINK_MODE": "copy",
        "UV_PYTHON_PREFERENCE": "only-managed",
        "HF_HOME": str(d / "cache-hf"),
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUNBUFFERED": "1",
        "ACESTEP_CHECKPOINTS_DIR": str(ckpt_dir()),
    })
    for k in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
        env.pop(k, None)
    return env


def _popen(cmd: list[str], cwd: Path | None = None) -> subprocess.Popen:
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    return subprocess.Popen([str(c) for c in cmd], cwd=str(cwd) if cwd else None, env=_env(),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                            errors="replace", bufsize=1, creationflags=flags)


def _suivre(proc: subprocess.Popen, progress, cancel, etape: str, journal: list[str]) -> dict:
    """Lit la sortie du programme : lignes JSON de progression, le reste va au journal."""
    from ..engine import Cancelled

    fin: dict = {}
    for line in proc.stdout:
        if cancel and cancel():
            proc.kill()
            proc.wait()
            raise Cancelled()
        line = line.rstrip()
        if line.startswith("{"):
            try:
                msg = json.loads(line)
            except ValueError:
                msg = None
            if isinstance(msg, dict):
                if "etape" in msg and progress:
                    progress(msg["etape"], float(msg.get("v", -1)))
                if "fini" in msg or "erreur" in msg:
                    fin = msg
                continue
        journal.append(line)
        if progress and etape and line:
            progress(f"{etape}  ·  {line[-90:]}", -1)
    proc.wait()
    if cancel and cancel():
        raise Cancelled()
    return fin


def installer(progress, cancel=None) -> None:
    """Installe le moteur (une seule fois, environ 10 Go). Reprend où il en était si on relance."""
    from ..engine import Cancelled, _download, log

    class _Job:
        def check(self):
            if cancel and cancel():
                raise Cancelled()

    uv = uv_exe()
    if uv is None:
        raise RuntimeError("Le programme d'installation « uv » est introuvable dans le logiciel.")
    d = dossier()
    journal: list[str] = []
    # 1. le code d'ACE-Step (version figée)
    if not (ace_dir() / "pyproject.toml").exists():
        zf = d / "ace-step.zip"
        _download(ACE_URL, zf, "Téléchargement d'ACE-Step 1.5", progress, _Job())
        progress("Décompression d'ACE-Step…", -1)
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            with zipfile.ZipFile(zf) as z:
                z.extractall(tmp)
            top = next(Path(tmp).iterdir())
            if ace_dir().exists():
                shutil.rmtree(ace_dir(), ignore_errors=True)
            shutil.move(str(top), str(ace_dir()))
        zf.unlink(missing_ok=True)
    shutil.copyfile(Path(__file__).with_name("worker.py"), worker_path())
    # 2. l'environnement Python (PyTorch pour cartes NVIDIA…), ~ 5 Go
    if not python_env().exists() or not (d / ".env-ok").exists():
        progress("Installation de Python et PyTorch pour la carte graphique (plusieurs Go, une seule fois)…", -1)
        fin = _suivre(_popen([uv, "sync", "--frozen", "--no-dev", "--python", "3.11"], ace_dir()), progress, cancel,
                      "Installation du moteur de musique", journal)
        if not python_env().exists():
            log("Musique IA : échec de uv sync :\n" + "\n".join(journal[-60:]))
            raise RuntimeError("L'installation du moteur de musique a échoué (voir le journal de diagnostic).")
        (d / ".env-ok").write_text("ok", encoding="utf-8")
        shutil.rmtree(d / "cache-uv", ignore_errors=True)   # paquets déjà installés : le cache ne sert plus
    # 3. le modèle (~ 5 Go)
    if not (ckpt_dir() / ".complet").exists():
        fin = _suivre(_popen([python_env(), worker_path(), "telecharger", "--ckpt", ckpt_dir()], ace_dir()),
                      progress, cancel, "Téléchargement du modèle", journal)
        if "erreur" in fin or not (ckpt_dir() / ".complet").exists():
            log("Musique IA : échec du téléchargement du modèle :\n" + "\n".join(journal[-60:]))
            raise RuntimeError(fin.get("erreur") or "Le téléchargement du modèle de musique a échoué.")
    shutil.rmtree(d / "cache-hf", ignore_errors=True)
    (d / ".complet").write_text(ACE_COMMIT, encoding="utf-8")
    log("Musique IA : moteur ACE-Step 1.5 installé")


def creer(description: str, duree: float, sortie: str | Path, progress=None, cancel=None, graine: int = -1,
          bpm: int | None = None, complet: bool = False) -> dict:
    """Compose une musique instrumentale de `duree` secondes (10 à 600) dans `sortie` (WAV)."""
    from ..engine import log

    if not installe():
        raise RuntimeError("Le moteur de musique n'est pas installé.")
    shutil.copyfile(Path(__file__).with_name("worker.py"), worker_path())  # toujours la version du logiciel
    sortie = Path(sortie).resolve()
    sortie.parent.mkdir(parents=True, exist_ok=True)
    params = {"caption": description, "duree": max(10.0, min(600.0, float(duree))), "graine": int(graine)}
    if bpm:
        params["bpm"] = int(bpm)
    if complet:
        params["complet"] = True
    journal: list[str] = []
    fin = _suivre(_popen([python_env(), worker_path(), "generer", "--ckpt", ckpt_dir(),
                          "--params", json.dumps(params, ensure_ascii=False), "--sortie", sortie], ace_dir()),
                  progress, cancel, "", journal)
    if "erreur" in fin or not sortie.exists():
        log("Musique IA : échec de la création :\n" + "\n".join(journal[-80:]))
        raise RuntimeError(fin.get("erreur") or "La musique n'a pas pu être créée (voir le journal de diagnostic).")
    log(f"Musique IA : {sortie.name} créée en {fin.get('duree_calcul')} s sur {fin.get('carte')}")
    return fin


def supprimer() -> None:
    shutil.rmtree(dossier(), ignore_errors=True)
