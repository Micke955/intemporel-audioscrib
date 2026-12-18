"""Création de musique de fond par IA, sur cet ordinateur : Stable Audio 3 (Stability AI).

* Avec une carte graphique NVIDIA : modèle « Medium » (le meilleur modèle téléchargeable pour la
  musique instrumentale, quelques secondes par musique).
* Sans carte graphique : modèle « Small-Music » (plus léger, tourne sur le processeur).

Le moteur est un module facultatif : à la première utilisation, le logiciel installe dans son dossier
de données un environnement Python séparé (uv, PyTorch, Stable Audio 3) puis le modèle. Le
téléchargement du modèle demande une clé d'accès Hugging Face (gratuite) et l'acceptation de sa
licence ; ensuite tout fonctionne hors ligne. Rien n'est envoyé : seule la description de la musique
est utilisée, en local. « Powered by Stability AI »."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

SA3_COMMIT = "4007b6f2987bcb760626c2b4ae3e3541753984e9"
SA3_URL = f"https://codeload.github.com/Stability-AI/stable-audio-3/zip/{SA3_COMMIT}"
TORCH_CUDA_INDEX = "https://download.pytorch.org/whl/cu126"
TORCH_VERSIONS = ("torch==2.7.1", "torchaudio==2.7.1")
LICENCE = ("Stability AI Community License : les musiques créées t'appartiennent et peuvent être utilisées, "
           "y compris commercialement, tant que le chiffre d'affaires reste sous 1 million de dollars par an. "
           "Modèle entraîné sur des données sous licence. Powered by Stability AI.")
PAGES_LICENCE = {"medium": "https://huggingface.co/stabilityai/stable-audio-3-medium",
                 "small-music": "https://huggingface.co/stabilityai/stable-audio-3-small-music"}
TAILLE_GO = {"medium": 16, "small-music": 5}

STYLES = {
    "Piano doux et nostalgique": "soft nostalgic solo piano, slow tempo, gentle, warm, emotional, calm background music",
    "Guitare acoustique chaleureuse": "warm acoustic guitar fingerpicking, gentle, folk, calm, intimate background music",
    "Cordes émouvantes": "emotional string ensemble, cello and violins, slow, cinematic, tender, background score",
    "Ambiance calme": "ambient calm pads, soft textures, peaceful, slow evolving, relaxing background",
    "Accordéon, bal d'autrefois": "french musette accordion waltz, nostalgic, old-fashioned, gentle, instrumental",
    "Jazz feutré": "soft jazz trio, brushed drums, upright bass, mellow piano, relaxed, late night, instrumental",
    "Boîte à musique": "music box lullaby, delicate, tender, childhood memories, slow, instrumental",
}
NEGATIF = "vocals, singing, voice, lyrics, speech, distorted, low quality, noisy"


def dossier() -> Path:
    from ..engine import models_dir

    d = models_dir() / "musique"
    d.mkdir(parents=True, exist_ok=True)
    return d


def sa3_dir() -> Path:
    return dossier() / "sa3"


def python_env() -> Path:
    v = sa3_dir() / ".venv"
    return v / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def worker_path() -> Path:
    return dossier() / "worker.py"


def _etat_path() -> Path:
    return dossier() / "etat.json"


def etat() -> dict:
    try:
        return json.loads(_etat_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _set_etat(**k) -> None:
    e = etat()
    e.update(k)
    _etat_path().write_text(json.dumps(e, indent=1, ensure_ascii=False), encoding="utf-8")


CAPACITE_MIN = 7.0   # cartes NVIDIA de 2018 et après (RTX) ; les plus anciennes calculent sur le processeur


def capacite_gpu() -> float | None:
    """Capacité de calcul de la carte NVIDIA (ex. 5.0 pour une GTX 960M), ou None si inconnue."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        r = subprocess.run([exe, "--query-gpu=compute_cap", "--format=csv,noheader"], capture_output=True,
                           text=True, timeout=15, creationflags=flags)
        valeurs = [float(v) for v in r.stdout.split() if v.replace(".", "", 1).isdigit()]
        return min(valeurs) if valeurs else None
    except Exception:
        return None


def _gpu() -> bool:
    """Carte graphique utilisée pour la musique seulement si elle est récente : un calcul très long
    sur une carte ancienne peut figer tout l'ordinateur. Dans le doute, le processeur."""
    try:
        from ..engine import _cuda_available

        if not _cuda_available():
            return False
    except Exception:
        return False
    cap = capacite_gpu()
    return cap is not None and cap >= CAPACITE_MIN


def modele_conseille() -> str:
    return "medium" if _gpu() else "small-music"


def modele() -> str:
    return etat().get("modele") or modele_conseille()


def installe() -> bool:
    e = etat()
    return bool(e.get("complet")) and python_env().exists() and e.get("modele") in TAILLE_GO


# ---------------------------------------------------------------- clé Hugging Face

def _cle_path() -> Path:
    return dossier() / "cle-huggingface.txt"


def cle() -> str:
    try:
        return _cle_path().read_text(encoding="utf-8").strip()
    except OSError:
        return os.environ.get("HF_TOKEN", "").strip()


def enregistrer_cle(valeur: str) -> None:
    valeur = valeur.strip()
    if valeur:
        _cle_path().write_text(valeur, encoding="utf-8")


# ---------------------------------------------------------------- lancement des programmes

def uv_exe() -> Path | None:
    """uv est livré avec le logiciel (dossier du programme), sinon cherché sur l'ordinateur."""
    bases = []
    if getattr(sys, "frozen", False):
        bases.append(Path(sys.executable).parent)
        if hasattr(sys, "_MEIPASS"):
            bases.append(Path(sys._MEIPASS))
    bases.append(Path(__file__).resolve().parent)
    for b in bases:
        for n in ("uv.exe", "uv"):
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


def _env(hors_ligne: bool = False) -> dict:
    env = dict(os.environ)
    d = dossier()
    env.update({
        "UV_PYTHON_INSTALL_DIR": str(d / "uv-pythons"),   # dossier neuf : l'ancien « python » peut contenir des jonctions bloquées
        "UV_CACHE_DIR": str(d / "cache-uv"),
        "UV_LINK_MODE": "copy",
        "UV_PYTHON_PREFERENCE": "only-system",
        "UV_PYTHON_DOWNLOADS": "manual",
        "UV_PYTHON_INSTALL_BIN": "0",        # rien dans ~/.local/bin
        "UV_PYTHON_INSTALL_REGISTRY": "0",   # rien dans le registre Windows
        "HF_HOME": str(d / "huggingface"),
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "HF_HUB_DISABLE_PROGRESS_BARS": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUNBUFFERED": "1",
    })
    if hors_ligne:
        env["HF_HUB_OFFLINE"] = "1"
        env.pop("HF_TOKEN", None)
    elif cle():
        env["HF_TOKEN"] = cle()
    for k in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
        env.pop(k, None)
    return env


def _popen(cmd: list, cwd: Path | None = None, hors_ligne: bool = False) -> subprocess.Popen:
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    return subprocess.Popen([str(c) for c in cmd], cwd=str(cwd) if cwd else None, env=_env(hors_ligne),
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
    fin["code"] = proc.returncode
    return fin


def _cle_masquee(texte: str) -> str:
    c = cle()
    return texte.replace(c, "hf_***") if c else texte


def _est_lien(p: Path) -> bool:
    """Lien symbolique ou « jonction » Windows (que certains ordinateurs refusent de traverser)."""
    try:
        if p.is_symlink():
            return True
        import stat

        return bool(getattr(os.lstat(p), "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
    except OSError:
        return True


def _effacer(chemin: Path) -> None:
    """Supprime un dossier qui peut contenir des jonctions Windows : chaque jonction est retirée
    elle-même (os.rmdir), sans jamais entrer dedans — y entrer déclenche l'erreur 448."""
    if not chemin.exists() and not _est_lien(chemin):
        return
    if _est_lien(chemin):
        try:
            os.rmdir(chemin)
        except OSError:
            try:
                os.unlink(chemin)
            except OSError:
                pass
        return
    if chemin.is_dir():
        try:
            enfants = list(chemin.iterdir())
        except OSError:
            enfants = []
        for e in enfants:
            _effacer(e)
        try:
            os.rmdir(chemin)
        except OSError:
            shutil.rmtree(chemin, ignore_errors=True)
    else:
        try:
            chemin.unlink()
        except OSError:
            pass


def _python_autonome(uv: Path, progress, cancel, journal: list[str]) -> Path:
    """Un Python 3.11 complet dans un dossier ordinaire (sans jonction) : uv le télécharge,
    puis on le range dans « musique/py ». Évite l'erreur Windows 448 (« point de montage
    non approuvé ») sur les ordinateurs qui refusent de traverser les jonctions."""
    from ..engine import log

    d = dossier()
    cible = d / "py"
    exe = cible / ("python.exe" if sys.platform == "win32" else "bin/python3")
    if exe.exists():
        return exe
    tmp = d / "python-telechargement"
    _effacer(tmp)
    proc = _popen([uv, "python", "install", "3.11", "--install-dir", tmp], d)
    _suivre(proc, progress, cancel, "Téléchargement de Python", journal)
    # uv peut échouer APRÈS avoir tout extrait (au moment de créer la jonction « 3.11 ») :
    # le vrai dossier, au numéro de version complet, est utilisable.
    trouves = sorted(p for p in tmp.glob("cpython-3.11.*") if p.is_dir() and not _est_lien(p)) if tmp.exists() else []
    for dossier_py in reversed(trouves):
        candidat = dossier_py / ("python.exe" if sys.platform == "win32" else "bin/python3")
        if candidat.exists():
            _effacer(cible)
            shutil.move(str(dossier_py), str(cible))
            break
    _effacer(tmp)
    if not exe.exists():
        log("Musique IA : Python introuvable après téléchargement :\n" + "\n".join(journal[-40:]))
        raise RuntimeError("Le téléchargement de Python pour le moteur de musique a échoué (voir le journal).")
    return exe


def installer(progress, cancel=None, modele_choisi: str | None = None) -> None:
    """Installe le moteur (une seule fois). Reprend où il en était si on relance."""
    from ..engine import Cancelled, _download, log

    class _Job:
        def check(self):
            if cancel and cancel():
                raise Cancelled()

    m = modele_choisi or modele_conseille()
    uv = uv_exe()
    if uv is None:
        raise RuntimeError("Le programme d'installation « uv » est introuvable dans le logiciel.")
    if not cle():
        raise RuntimeError("Il faut d'abord indiquer ta clé d'accès Hugging Face.")
    d = dossier()
    libre_go = shutil.disk_usage(d).free / 1e9
    besoin_go = TAILLE_GO.get(m, 16) + 8   # modèle + PyTorch + marge
    if libre_go < besoin_go:
        raise RuntimeError(f"Pas assez de place sur le disque : il faut environ {besoin_go} Go libres, "
                           f"il en reste {libre_go:.0f}.")
    for ancien in ("ace", "checkpoints", "cache-hf", "python", "python-telechargement"):
        _effacer(d / ancien)   # ancien moteur, essais précédents (jonctions comprises)
    for ancien in (".complet", ".env-ok"):
        (d / ancien).unlink(missing_ok=True)
    journal: list[str] = []
    # 1. le code de Stable Audio 3 (version figée)
    if not (sa3_dir() / "pyproject.toml").exists():
        zf = d / "stable-audio-3.zip"
        _download(SA3_URL, zf, "Téléchargement de Stable Audio 3", progress, _Job())
        progress("Décompression…", -1)
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            with zipfile.ZipFile(zf) as z:
                z.extractall(tmp)
            top = next(Path(tmp).iterdir())
            shutil.rmtree(sa3_dir(), ignore_errors=True)
            shutil.move(str(top), str(sa3_dir()))
        zf.unlink(missing_ok=True)
    shutil.copyfile(Path(__file__).with_name("worker.py"), worker_path())
    # 2. l'environnement Python ; PyTorch pour carte NVIDIA si le modèle Medium est choisi
    if not python_env().exists() or not etat().get("env"):
        progress("Installation de Python (une seule fois)…", -1)
        py = _python_autonome(uv, progress, cancel, journal)
        _effacer(sa3_dir() / ".venv")   # un essai précédent inachevé
        progress("Installation de PyTorch et de Stable Audio 3 (plusieurs Go, une seule fois)…", -1)
        _suivre(_popen([uv, "sync", "--frozen", "--no-dev", "--python", py], sa3_dir()), progress, cancel,
                "Installation du moteur de musique", journal)
        if not python_env().exists():
            log("Musique IA : échec de uv sync :\n" + "\n".join(journal[-60:]))
            raise RuntimeError("L'installation du moteur de musique a échoué (voir le journal de diagnostic).")
        _set_etat(env=True, torch_cuda=False)
    if m == "medium" and sys.platform == "win32" and _gpu() and not etat().get("torch_cuda"):
        progress("Installation de PyTorch pour la carte graphique NVIDIA (environ 2,5 Go)…", -1)
        fin = _suivre(_popen([uv, "pip", "install", "--python", python_env(), "--index-url", TORCH_CUDA_INDEX,
                              "--reinstall-package", "torch", "--reinstall-package", "torchaudio", *TORCH_VERSIONS],
                             sa3_dir()), progress, cancel, "PyTorch pour carte graphique", journal)
        if fin.get("code"):
            log("Musique IA : échec de PyTorch CUDA :\n" + "\n".join(journal[-60:]))
            raise RuntimeError("L'installation de PyTorch pour la carte graphique a échoué (voir le journal).")
        _set_etat(torch_cuda=True)
    shutil.rmtree(d / "cache-uv", ignore_errors=True)   # paquets installés : le cache ne sert plus
    # 3. le modèle (clé Hugging Face nécessaire)
    if etat().get("telecharge") != m:
        fin = _suivre(_popen([python_env(), worker_path(), "telecharger", "--modele", m], sa3_dir()),
                      progress, cancel, "Téléchargement du modèle", journal)
        if "erreur" in fin or fin.get("code"):
            log("Musique IA : échec du téléchargement du modèle :\n" + _cle_masquee("\n".join(journal[-60:])))
            raise RuntimeError(fin.get("erreur") or "Le téléchargement du modèle de musique a échoué.")
        _set_etat(telecharge=m, carte=fin.get("carte"), cuda=fin.get("cuda"))
    # cache de morceaux du téléchargement (doublon du modèle) : inutile une fois le modèle en place
    shutil.rmtree(d / "huggingface" / "xet", ignore_errors=True)
    _set_etat(modele=m, complet=True, commit=SA3_COMMIT)
    log(f"Musique IA : Stable Audio 3 ({m}) installé, calcul sur {etat().get('carte')}")


def creer(description: str, duree: float, sortie: str | Path, progress=None, cancel=None, graine: int = -1) -> dict:
    """Compose une musique instrumentale de `duree` secondes dans `sortie` (WAV stéréo 44,1 kHz)."""
    from ..engine import log

    if not installe():
        raise RuntimeError("Le moteur de musique n'est pas installé.")
    shutil.copyfile(Path(__file__).with_name("worker.py"), worker_path())  # toujours la version du logiciel
    sortie = Path(sortie).resolve()
    sortie.parent.mkdir(parents=True, exist_ok=True)
    params = {"prompt": description, "duree": float(duree), "graine": int(graine), "negatif": NEGATIF}
    journal: list[str] = []
    m = modele()
    # Carte graphique seulement si elle est récente (sinon processeur d'emblée), puis processeur si
    # elle refuse. Une erreur CUDA abîme le programme qui l'a eue : chaque essai est un nouveau programme.
    essais = [{}, {"appareil": "cpu"}] if _gpu() else [{"appareil": "cpu"}]
    fin: dict = {}
    for n, extra in enumerate(essais):
        if n and not _erreur_carte(fin):
            break
        if n:
            log(f"Musique IA : la carte graphique a échoué ({fin.get('erreur')}), nouvel essai : {extra}")
            if progress:
                progress("La carte graphique a refusé ce calcul : nouvel essai " +
                         ("sur le processeur (plus lent)…" if extra.get("appareil") == "cpu" else "en précision normale…"), -1)
        sortie.unlink(missing_ok=True)
        p = dict(params, **extra)
        fin = _suivre(_popen([python_env(), worker_path(), "generer", "--modele", m,
                              "--params", json.dumps(p, ensure_ascii=False), "--sortie", sortie], sa3_dir(),
                             hors_ligne=True), progress, cancel, "", journal)
        if "erreur" not in fin and sortie.exists():
            break
    if "erreur" in fin or not sortie.exists():
        log("Musique IA : échec de la création :\n" + "\n".join(journal[-80:]))
        raise RuntimeError(fin.get("erreur") or "La musique n'a pas pu être créée (voir le journal de diagnostic).")
    log(f"Musique IA : {sortie.name} créée en {fin.get('duree_calcul')} s ({m}, {fin.get('carte')})")
    return fin


def _erreur_carte(fin: dict) -> bool:
    texte = str(fin.get("erreur", "")) + " " + str(fin.get("code", ""))
    return any(k in texte for k in ("CUDA", "cuda", "cuDNN", "cublas", "CUBLAS", "illegal", "out of memory",
                                    "no kernel image", "device-side")) or (fin.get("code") not in (0, None)
                                                                           and "erreur" not in fin)


def duree_max() -> float:
    return 380.0 if modele() == "medium" else 120.0


def supprimer() -> None:
    cle_actuelle = cle()
    _effacer(dossier())
    if cle_actuelle:   # on garde la clé : pas besoin de la redemander
        enregistrer_cle(cle_actuelle)
