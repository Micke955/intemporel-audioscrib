"""Catalogue des modules d'IA : téléchargement depuis le logiciel (une seule fois), contrôle
d'intégrité SHA-256, activation / désactivation, suppression. Aucun module n'est
obligatoire : le logiciel fonctionne sans eux (filtre classique, pas de détection)."""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Module:
    id: str
    nom: str
    role: str
    licence: str
    url: str
    sha256: str
    taille: int              # octets téléchargés
    fichier: str             # fichier principal une fois installé (relatif au dossier du module)
    archive: bool = False    # .tar.bz2 à extraire
    garder: tuple[str, ...] = ()  # fichiers à garder de l'archive
    windows_seulement: bool = False
    source: str = ""

    @property
    def taille_mo(self) -> float:
        return self.taille / 1e6


MODULES: dict[str, Module] = {m.id: m for m in (
    Module(
        "deepfilternet3", "DeepFilterNet3", "Réduction du bruit de fond (haute qualité, 48 kHz)",
        "MIT ou Apache 2.0 (code et modèle)",
        "https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/deep-filter-0.5.6-x86_64-pc-windows-msvc.exe",
        "75e11fa16445f560cb6b021521ddb89e89270d13b83089705d98776f58fd7915", 26912256,
        "deep-filter.exe", windows_seulement=True, source="github.com/Rikorose/DeepFilterNet",
    ),
    Module(
        "dpdfnet", "DPDFNet", "Réduction du bruit de fond (dérivé de DeepFilterNet, 48 kHz)",
        "Apache 2.0 (code et modèle)",
        "https://github.com/k2-fsa/sherpa-onnx/releases/download/speech-enhancement-models/dpdfnet2_48khz_hr.onnx",
        "0b399f8a58dc4d70d8cd97541f5c39869406145193b957d00a03b66070944928", 10596848,
        "dpdfnet2_48khz_hr.onnx", source="github.com/ceva-ip/DPDFNet",
    ),
    Module(
        "ced", "CED-Mini", "Détection des bruits : toux, éternuements, clavier, musique… (527 sons, comme YAMNet)",
        "Apache 2.0",
        "https://github.com/k2-fsa/sherpa-onnx/releases/download/audio-tagging-models/sherpa-onnx-ced-mini-audio-tagging-2024-04-19.tar.bz2",
        "bec8bfa0af2c20ec3a9e7c6dd6c92d0fb6e96d6b25370ebe7a48e7283a60a02c", 47658399,
        "model.int8.onnx", archive=True, garder=("model.int8.onnx", "class_labels_indices.csv"),
        source="github.com/RicherMans/CED",
    ),
    Module(
        "silero", "Silero VAD", "Repérage de la parole (protège les voix pendant le nettoyage)",
        "MIT",
        "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx",
        "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6", 643854,
        "silero_vad.onnx", source="github.com/snakers4/silero-vad",
    ),
)}


def root() -> Path:
    from ..engine import models_dir

    path = models_dir() / "nettoyage"
    path.mkdir(parents=True, exist_ok=True)
    return path


def dossier(module_id: str) -> Path:
    return root() / module_id


def chemin(module_id: str) -> Path:
    return dossier(module_id) / MODULES[module_id].fichier


def disponible_ici(module_id: str) -> bool:
    return not MODULES[module_id].windows_seulement or sys.platform == "win32"


def installe(module_id: str) -> bool:
    return (dossier(module_id) / ".complet").exists() and chemin(module_id).exists()


# ---------------------------------------------------------------- activation

def _etat_path() -> Path:
    return root() / "modules.json"


def _etat() -> dict:
    try:
        return json.loads(_etat_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def active(module_id: str) -> bool:
    return module_id not in _etat().get("desactives", [])


def set_active(module_id: str, on: bool) -> None:
    etat = _etat()
    off = set(etat.get("desactives", []))
    off.discard(module_id) if on else off.add(module_id)
    etat["desactives"] = sorted(off)
    _etat_path().write_text(json.dumps(etat, indent=1), encoding="utf-8")


def utilisable(module_id: str) -> bool:
    """Installé, activé et compatible avec cet ordinateur."""
    return disponible_ici(module_id) and installe(module_id) and active(module_id)


# ---------------------------------------------------------------- installation

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class _Annulable:
    def __init__(self, cancel=None):
        self.cancel = cancel

    def check(self):
        if self.cancel is not None and self.cancel():
            from ..engine import Cancelled

            raise Cancelled()


def installer(module_id: str, progress, cancel=None) -> Path:
    """Télécharge (avec reprise), vérifie l'empreinte SHA-256 puis installe le module."""
    from ..engine import _download, log

    m = MODULES[module_id]
    if not disponible_ici(module_id):
        raise RuntimeError(f"{m.nom} ne fonctionne que sous Windows.")
    if installe(module_id):
        return chemin(module_id)
    d = dossier(module_id)
    d.mkdir(parents=True, exist_ok=True)
    dest = d / ("archive.tar.bz2" if m.archive else m.fichier)
    _download(m.url, dest, f"Téléchargement de {m.nom} ({m.taille_mo:.0f} Mo, une seule fois)", progress, _Annulable(cancel))
    progress(f"Vérification de {m.nom}…", -1)
    got = sha256(dest)
    if got != m.sha256:
        dest.unlink(missing_ok=True)
        log(f"Module {module_id} : empreinte {got} au lieu de {m.sha256}")
        raise RuntimeError(f"Le fichier téléchargé pour {m.nom} est abîmé ou a été modifié : il a été supprimé. Réessaie.")
    if m.archive:
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            with tarfile.open(dest) as tar:
                tar.extractall(tmp, filter="data") if sys.version_info >= (3, 12) else tar.extractall(tmp)
            for name in m.garder:
                found = next(Path(tmp).rglob(name), None)
                if found is None:
                    raise RuntimeError(f"{m.nom} : {name} manquant dans l'archive")
                shutil.move(str(found), d / name)
        dest.unlink(missing_ok=True)
    (d / ".complet").write_text(m.sha256, encoding="utf-8")
    log(f"Module {module_id} installé ({m.taille_mo:.1f} Mo, SHA-256 vérifié)")
    return chemin(module_id)


def supprimer(module_id: str) -> None:
    shutil.rmtree(dossier(module_id), ignore_errors=True)


def resume() -> list[dict]:
    out = []
    for m in MODULES.values():
        out.append({
            "id": m.id, "nom": m.nom, "role": m.role, "licence": m.licence, "taille_mo": round(m.taille_mo, 1),
            "installe": installe(m.id), "active": active(m.id), "compatible": disponible_ici(m.id),
        })
    return out
