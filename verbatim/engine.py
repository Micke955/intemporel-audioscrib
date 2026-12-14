"""Moteur : décodage audio, transcription (Whisper via faster-whisper) et séparation des
intervenants (sherpa-onnx). Tout tourne en local ; seuls les modèles sont téléchargés,
une seule fois, au premier usage."""
from __future__ import annotations

import os
import shutil
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import APP_NAME
from .align import SpeakerSegment, boundary_hypotheses, group_turns, label_words, number_speakers
from .model import Project, Word, default_speaker_name

SAMPLE_RATE = 16000

# Qualités proposées : nom affiché -> modèle Whisper.
QUALITIES = {
    "rapide": ("Rapide", "small"),
    "equilibre": ("Équilibrée", "medium"),
    "precis": ("Précise (recommandée)", "large-v3-turbo"),
}
DEFAULT_QUALITY = "precis"

LANGUAGES = {
    "fr": "Français", "en": "Anglais", "es": "Espagnol", "de": "Allemand", "it": "Italien",
    "pt": "Portugais", "nl": "Néerlandais", "ar": "Arabe", "": "Détection automatique",
}

SEGMENTATION_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-segmentation-models/"
    "sherpa-onnx-pyannote-segmentation-3-0.tar.bz2"
)
_EMB_BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
# Modèles d'empreinte vocale (reconnaître qu'une voix est la même tout au long de l'entretien).
EMBEDDINGS = {
    "titanet-small": (_EMB_BASE + "nemo_en_titanet_small.onnx",
                      "ad4a1802485d8b34c722d2a9d04249662f2ece5d28a7a039063ca22f515a789e"),
    "wespeaker-resnet34": (_EMB_BASE + "wespeaker_en_voxceleb_resnet34_LM.onnx",
                           "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b"),
    "campplus": (_EMB_BASE + "3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx",
                 "98daf9bcf1c8abf3db374fec4c27a5eda7c58705bb3f180d057b085a72a88bb5"),
    "titanet-large": (_EMB_BASE + "nemo_en_titanet_large.onnx",
                      "d51abcf31717ef28162f26acb9d44dd4127c3d44c9b8624f699f3425daca8e77"),
}
# Choix mesuré (banc d'essai des intervenants, 5 situations de synthèse + 2 vraies réunions AMI) :
# WeSpeaker ResNet34 (l'empreinte de pyannote Community-1) est le plus régulier : DER moyen 17,4 %
# contre 21,3 % (TitaNet-small, qui ne trouvait qu'1 personne sur 4 dans IS1009a), 20,2 % (CAM++)
# et 23,9 % (TitaNet-large) ; environ deux fois plus lent que TitaNet-small pour cette étape.
DEFAULT_EMBEDDING = "wespeaker-resnet34"
EMBEDDING_URL = EMBEDDINGS[DEFAULT_EMBEDDING][0]

Progress = Callable[[str, float], None]  # (étape à afficher, avancement 0..1)


class Cancelled(Exception):
    pass


def data_dir() -> Path:
    base = os.environ.get("VERBATIM_DATA") or os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    path = Path(base) / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def log_path() -> Path:
    return data_dir() / "journal.txt"


def log(message: str) -> None:
    """Journal de diagnostic (utile si une transcription n'aboutit pas)."""
    try:
        path = log_path()
        if path.exists() and path.stat().st_size > 2_000_000:
            path.replace(path.with_suffix(".ancien.txt"))
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {message}\n")
    except OSError:
        pass


def models_dir() -> Path:
    path = data_dir() / "modeles"
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass
class Settings:
    language: str = "fr"            # "" = détection automatique
    quality: str = DEFAULT_QUALITY
    num_speakers: int = 0           # 0 = automatique
    threshold: float = 0.5          # séparation automatique : plus bas = plus d'intervenants
    device: str = "auto"            # auto, cpu, cuda
    embedding: str = field(default_factory=lambda: os.environ.get("VERBATIM_EMBEDDING", DEFAULT_EMBEDDING))


@dataclass
class Job:
    audio_path: str
    settings: Settings = field(default_factory=Settings)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    # Si un projet est fourni : on refait seulement la séparation des intervenants (texte conservé).
    project: Project | None = None

    def check(self) -> None:
        if self.cancel_event.is_set():
            raise Cancelled()


# ---------------------------------------------------------------- téléchargements

def _download(url: str, dest: Path, label: str, progress: Progress, job: Job | None,
              base: int = 0, grand_total: int = 0) -> int:
    """Télécharge avec reprise (si la connexion coupe, on repart où on en était) et
    affiche la progression. Renvoie le nombre d'octets du fichier."""
    tmp = dest.with_suffix(dest.suffix + ".part")
    last_error: Exception | None = None
    for attempt in range(6):
        have = tmp.stat().st_size if tmp.exists() else 0
        headers = {"User-Agent": f"{APP_NAME}/1.0"}
        if have:
            headers["Range"] = f"bytes={have}-"
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=30) as response:
                if have and response.status != 206:  # le serveur ne reprend pas : on recommence
                    have = 0
                length = int(response.headers.get("Content-Length") or 0)
                total = have + length if length else 0
                started, done = time.monotonic(), have
                with open(tmp, "ab" if have else "wb") as out:
                    while True:
                        if job:
                            job.check()
                        chunk = response.read(1 << 18)
                        if not chunk:
                            break
                        out.write(chunk)
                        done += len(chunk)
                        speed = (done - have) / max(time.monotonic() - started, 0.5)
                        overall_done = base + done
                        overall_total = grand_total or total
                        text = f"{label} — {overall_done / 1e6:,.0f} / {overall_total / 1e6:,.0f} Mo".replace(",", " ")
                        if speed > 0 and overall_total:
                            text += f", encore {_clock((overall_total - overall_done) / speed)}"
                        progress(text, overall_done / overall_total if overall_total else -1)
            if total and tmp.stat().st_size < total:
                raise OSError("téléchargement incomplet")
            os.replace(tmp, dest)
            return dest.stat().st_size
        except Cancelled:
            raise
        except Exception as exc:  # coupure réseau : nouvel essai après une pause
            last_error = exc
            code = getattr(exc, "code", None)
            if code == 416:  # reprise impossible : on repart de zéro
                tmp.unlink(missing_ok=True)
            elif code and 400 <= code < 500 and code != 429:
                log(f"Téléchargement {url} : {exc!r}")
                break
            log(f"Téléchargement {url} : essai {attempt + 1} échoué ({exc!r})")
            progress(f"{label} — connexion interrompue, nouvel essai…", -1)
            for _ in range(10 * (attempt + 1)):
                if job:
                    job.check()
                time.sleep(0.3)
    raise RuntimeError(
        f"Impossible de télécharger {dest.name} ({last_error}). Vérifie la connexion Internet "
        "(ou un pare-feu / antivirus qui bloquerait huggingface.co et github.com), puis relance : "
        "le téléchargement reprendra où il s'est arrêté."
    )


def diarization_models(progress: Progress, job: Job | None = None, embedding_id: str = DEFAULT_EMBEDDING) -> tuple[Path, Path]:
    root = models_dir() / "intervenants"
    root.mkdir(exist_ok=True)
    segmentation = root / "segmentation-3-0" / "model.onnx"
    if not segmentation.exists():
        archive = root / "segmentation.tar.bz2"
        _download(SEGMENTATION_URL, archive, "Téléchargement du modèle de voix (une seule fois)", progress, job)
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            with tarfile.open(archive) as tar:
                tar.extractall(tmp, filter="data") if sys.version_info >= (3, 12) else tar.extractall(tmp)
            found = next(Path(tmp).rglob("model.onnx"))
            segmentation.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(found), segmentation)
        archive.unlink(missing_ok=True)
    url, digest = EMBEDDINGS.get(embedding_id, EMBEDDINGS[DEFAULT_EMBEDDING])
    embedding = root / Path(url).name
    if not embedding.exists():
        tmp = embedding.with_name(embedding.name + ".verif")
        _download(url, tmp, "Téléchargement du modèle d'empreinte vocale (une seule fois)", progress, job)
        import hashlib

        h = hashlib.sha256()
        with open(tmp, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != digest:
            tmp.unlink(missing_ok=True)
            raise RuntimeError("Le modèle d'empreinte vocale téléchargé est abîmé : il a été supprimé. Relance pour réessayer.")
        os.replace(tmp, embedding)
    return segmentation, embedding


# ---------------------------------------------------------------- audio

def load_audio(path: str):
    """Décode n'importe quel fichier audio ou vidéo en mono 16 kHz (tableau float32)."""
    from faster_whisper.audio import decode_audio

    return decode_audio(path, sampling_rate=SAMPLE_RATE)


# ---------------------------------------------------------------- séparation des intervenants

def diarize(audio, settings: Settings, progress: Progress, job: Job | None = None) -> list[SpeakerSegment]:
    import sherpa_onnx

    if settings.num_speakers == 1:
        return []
    segmentation, embedding = diarization_models(progress, job, settings.embedding)
    threads = max(1, (os.cpu_count() or 2) - 1)
    config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(model=str(segmentation)),
            num_threads=threads,
        ),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(embedding), num_threads=threads),
        clustering=sherpa_onnx.FastClusteringConfig(
            num_clusters=settings.num_speakers if settings.num_speakers > 1 else -1,
            threshold=settings.threshold,
        ),
        min_duration_on=0.3,
        min_duration_off=0.5,
    )
    if not config.validate():
        raise RuntimeError("Configuration de la séparation des intervenants invalide.")
    sd = sherpa_onnx.OfflineSpeakerDiarization(config)

    def callback(done: int, total: int) -> int:
        progress("Séparation des intervenants…", done / max(total, 1))
        return 1 if job is not None and job.cancel_event.is_set() else 0

    progress("Séparation des intervenants…", 0.0)
    result = sd.process(audio, callback=callback).sort_by_start_time()
    if job:
        job.check()
    segments = [SpeakerSegment(r.start, r.end, f"spk{r.speaker}") for r in result]
    log(f"Séparation de base : {len({s.speaker for s in segments})} voix sur {len(segments)} passages")
    if settings.num_speakers == 0 and len({s.speaker for s in segments}) > 1:
        segments = refine_speakers(audio, segments, embedding, progress, job)
    elif settings.num_speakers > 1 and len(segments) > 1:
        # nombre imposé : même regroupement par empreintes vocales (mesuré : 32 % -> 17 % d'erreur
        # sur deux voix d'homme proches, banc d'essai des intervenants)
        segments = refine_speakers(audio, segments, embedding, progress, job, forced=settings.num_speakers)
    return segments


MAX_CLUSTERED = 800


def refine_speakers(audio, segments: list[SpeakerSegment], embedding_model: Path, progress: Progress,
                    job: Job | None = None, forced: int = 0) -> list[SpeakerSegment]:
    """Compte les personnes à partir des empreintes vocales de chaque passage
    (évite de voir 10 intervenants là où il n'y en a que 2)."""
    import numpy as np
    import sherpa_onnx

    from .speakers import choose_speakers, nearest

    threads = max(1, (os.cpu_count() or 2) - 1)
    extractor = sherpa_onnx.SpeakerEmbeddingExtractor(
        sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(embedding_model), num_threads=threads)
    )
    usable: list[int] = []
    vectors: list = []
    for n, seg in enumerate(segments):
        if job:
            job.check()
        duration = seg.end - seg.start
        if duration < 0.6:
            continue
        a, b = int(seg.start * SAMPLE_RATE), int(seg.end * SAMPLE_RATE)
        if duration > 12:
            middle = (a + b) // 2
            a, b = middle - 6 * SAMPLE_RATE, middle + 6 * SAMPLE_RATE
        stream = extractor.create_stream()
        stream.accept_waveform(SAMPLE_RATE, audio[a:b])
        stream.input_finished()
        if not extractor.is_ready(stream):
            continue
        vectors.append(np.asarray(extractor.compute(stream), dtype=np.float64))
        usable.append(n)
        if n % 10 == 0:
            progress("Reconnaissance des voix…", n / len(segments))
    if len(usable) < 2:
        return [SpeakerSegment(s.start, s.end, "v0") for s in segments]

    emb = np.vstack(vectors)
    dur = np.array([segments[i].end - segments[i].start for i in usable])
    top = np.argsort(-dur)[:MAX_CLUSTERED]
    labels_top = choose_speakers(emb[top], dur[top], forced)
    labels = np.full(len(usable), -1)
    labels[top] = labels_top
    centroids = np.vstack([emb[top][labels_top == k].mean(0) for k in np.unique(labels_top)])
    for i in range(len(usable)):
        if labels[i] < 0:
            labels[i] = nearest(centroids, emb[i])

    by_segment = dict(zip(usable, labels))
    usable_times = [((segments[i].start + segments[i].end) / 2, by_segment[i]) for i in usable]
    out = []
    for n, seg in enumerate(segments):
        if n in by_segment:
            label = by_segment[n]
        else:  # passage trop court pour une empreinte : même voix que le passage le plus proche
            middle = (seg.start + seg.end) / 2
            label = min(usable_times, key=lambda t: abs(t[0] - middle))[1]
        out.append(SpeakerSegment(seg.start, seg.end, f"v{int(label)}"))
    log(f"Après reconnaissance des voix : {len(np.unique(labels))} personne(s) sur {len(usable)} passages analysés")
    return out


# ---------------------------------------------------------------- transcription

WHISPER_REPOS = {
    "small": "Systran/faster-whisper-small",
    "medium": "Systran/faster-whisper-medium",
    "large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
}
WHISPER_FILES = ("config.json", "model.bin", "tokenizer.json", "preprocessor_config.json", "vocabulary.json", "vocabulary.txt")
HF = "https://huggingface.co"


def whisper_model(name: str, progress: Progress, job: Job | None = None) -> Path:
    """Dossier local du modèle Whisper, téléchargé fichier par fichier au premier usage."""
    folder = models_dir() / "whisper" / name
    done_mark = folder / ".complet"
    if done_mark.exists():
        return folder
    folder.mkdir(parents=True, exist_ok=True)
    repo = WHISPER_REPOS[name]
    progress("Recherche du modèle de transcription…", -1)
    listing = _json(f"{HF}/api/models/{repo}/tree/main")
    files = [(f["path"], int(f.get("size") or 0)) for f in listing if f.get("type") == "file" and f["path"] in WHISPER_FILES]
    if not any(p == "model.bin" for p, _ in files):
        raise RuntimeError(f"Modèle {repo} introuvable sur huggingface.co.")
    grand_total = sum(size for _, size in files)
    base = 0
    for path, size in sorted(files, key=lambda f: f[1]):
        target = folder / path
        if not (target.exists() and (not size or target.stat().st_size == size)):
            _download(f"{HF}/{repo}/resolve/main/{path}", target,
                      "Téléchargement du modèle de transcription (une seule fois)", progress, job, base, grand_total)
        base += size
    done_mark.write_text(repo, encoding="utf-8")
    return folder


def _json(url: str):
    import json

    last_error = None
    for attempt in range(4):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": f"{APP_NAME}/1.0"})
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            last_error = exc
            log(f"{url} : essai {attempt + 1} échoué ({exc!r})")
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(
        f"Impossible de joindre huggingface.co ({last_error}). Vérifie la connexion Internet "
        "ou un pare-feu / antivirus qui bloquerait ce site."
    )


def _load_whisper(settings: Settings, progress: Progress, job: Job | None = None):
    from faster_whisper import WhisperModel

    name = QUALITIES.get(settings.quality, QUALITIES[DEFAULT_QUALITY])[1]
    folder = whisper_model(name, progress, job)
    progress("Chargement du modèle de transcription…", -1)
    devices = ["cuda", "cpu"] if settings.device == "auto" else [settings.device]
    if settings.device == "auto" and not _cuda_available():
        devices = ["cpu"]
    last_error = None
    for device in devices:
        try:
            compute = "float16" if device == "cuda" else "int8"
            threads = os.cpu_count() or 4
            model = WhisperModel(str(folder), device=device, compute_type=compute, cpu_threads=threads)
            log(f"Modèle {name} chargé sur {device} ({compute})")
            return model, device
        except Exception as exc:  # carte graphique absente ou pilotes incomplets : on passe au processeur
            last_error = exc
            log(f"Chargement sur {device} impossible : {exc!r}")
    raise RuntimeError(f"Impossible de charger le modèle de transcription : {last_error}")


def _cuda_available() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def transcribe(audio, settings: Settings, progress: Progress, job: Job | None = None) -> tuple[list[Word], str]:
    model, device = _load_whisper(settings, progress, job)
    duration = len(audio) / SAMPLE_RATE
    segments, info = model.transcribe(
        audio,
        language=settings.language or None,
        task="transcribe",
        beam_size=5,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500},
        condition_on_previous_text=False,
    )
    words: list[Word] = []
    label = "Transcription" + (" (carte graphique)" if device == "cuda" else "")
    progress(f"{label}…", 0.0)
    started = time.monotonic()
    for segment in segments:
        if job:
            job.check()
        if segment.words:
            words.extend(Word(w.start, w.end, w.word, float(getattr(w, "probability", 1.0) or 0.0)) for w in segment.words)
        elif segment.text.strip():
            words.append(Word(segment.start, segment.end, segment.text))
        frac = min(segment.end / max(duration, 1), 1.0)
        text = f"{label}… {_clock(segment.end)} / {_clock(duration)}"
        elapsed = time.monotonic() - started
        if frac > 0.05 and elapsed > 10:
            text += f" — encore {_clock(elapsed / frac - elapsed)} environ"
        progress(text, frac)
    return words, info.language


def _clock(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


# ---------------------------------------------------------------- chaîne complète

STEPS = (("audio", 0.02), ("diarize", 0.25), ("transcribe", 0.73))


def run(job: Job, progress: Progress) -> Project:
    """Transcrit un enregistrement et renvoie le projet prêt pour l'éditeur."""
    log(f"Début : {job.audio_path} {job.settings}")
    try:
        return _run(job, progress)
    except Cancelled:
        log("Annulé par l'utilisateur")
        raise
    except Exception as exc:
        import traceback

        log("ÉCHEC\n" + traceback.format_exc())
        raise RuntimeError(f"{exc}\n\nDétails dans le journal : {log_path()}") from exc


def _run(job: Job, progress: Progress) -> Project:
    if job.project is not None:
        return _rediarize(job, progress)
    started = time.monotonic()

    def stage(index: int) -> Progress:
        before = sum(w for _, w in STEPS[:index])
        weight = STEPS[index][1]

        def report(text: str, value: float) -> None:
            overall = -1 if value < 0 else before + weight * max(0.0, min(1.0, value))
            progress(text, overall)

        return report

    stage(0)("Lecture de l'enregistrement…", 0.0)
    audio = load_audio(job.audio_path)
    duration = len(audio) / SAMPLE_RATE
    if duration < 0.5:
        raise RuntimeError("L'enregistrement est vide ou illisible.")
    job.check()

    try:
        segments = diarize(audio, job.settings, stage(1), job)
    except Cancelled:
        raise
    except Exception as exc:  # la transcription reste utile même sans séparation
        log(f"Séparation des intervenants impossible : {exc!r}")
        progress(f"Séparation des intervenants impossible ({exc}) : un seul intervenant.", -1)
        segments = []
    job.check()

    words, language = transcribe(audio, job.settings, stage(2), job)
    turns = _turns(audio, words, segments, job)
    number_speakers(turns)
    project = Project(audio_path=os.path.abspath(job.audio_path), language=language, turns=turns, duration=duration)
    project.speakers = {sid: default_speaker_name(sid) for sid in project.speaker_ids()}
    progress(f"Terminé en {_clock(time.monotonic() - started)}.", 1.0)
    log(f"Terminé : {len(turns)} répliques, {len(project.speaker_ids())} intervenant(s), {_clock(time.monotonic() - started)}")
    return project


def _turns(audio, words: list[Word], segments: list[SpeakerSegment], job: Job | None = None):
    labelled = label_words(words, segments)
    if len({s for _, s in labelled}) > 1:
        try:
            _, emb_model = diarization_models(lambda *_: None, job, job.settings.embedding if job else DEFAULT_EMBEDDING)
            labelled = refine_labels(audio, labelled, emb_model)
        except Cancelled:
            raise
        except Exception as exc:  # amélioration facultative : la séparation d'origine reste valable
            log(f"Ajustement des changements d'intervenant impossible : {exc!r}")
    return group_turns(labelled)


def make_embedder(audio, embedding_model: Path):
    """Fonction (début, fin) -> empreinte vocale normalisée (ou None si trop court)."""
    import numpy as np
    import sherpa_onnx

    extractor = sherpa_onnx.SpeakerEmbeddingExtractor(
        sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(embedding_model), num_threads=max(1, (os.cpu_count() or 2) - 1))
    )

    def embed(a: float, b: float):
        if b - a < 0.5:
            return None
        if b - a > 10:
            m = (a + b) / 2
            a, b = m - 5, m + 5
        stream = extractor.create_stream()
        stream.accept_waveform(SAMPLE_RATE, audio[int(a * SAMPLE_RATE):int(b * SAMPLE_RATE)])
        stream.input_finished()
        if not extractor.is_ready(stream):
            return None
        v = np.asarray(extractor.compute(stream), dtype=np.float64)
        return v / (np.linalg.norm(v) + 1e-9)

    return embed


def refine_labels(audio, labelled, embedding_model: Path, phrases_on: bool | None = None, tetes: bool | None = None):
    """Phrases entières attribuées à la voix la plus ressemblante, puis changements de voix
    restés au milieu d'une phrase recalés sur la ponctuation."""
    from .phrases import reattribuer

    if phrases_on is None:
        # désactivé : mesuré sur une vraie réunion (AMI EN2002b), 96,8 % -> 93,5 % de mots bien
        # attribués ; aucun gain ailleurs. Gardé pour de futurs essais (VERBATIM_PHRASES=1).
        phrases_on = os.environ.get("VERBATIM_PHRASES", "0") == "1"
    embed = make_embedder(audio, embedding_model)
    if phrases_on:
        labelled, n = reattribuer(labelled, embed)
        if n:
            log(f"Phrases réattribuées d'après l'empreinte vocale : {n}")
    return fix_boundaries(audio, labelled, embedding_model, embed=embed, tetes=tetes)


TETES_MARGE = 0.10  # écart d'empreinte exigé pour déplacer une phrase entière d'une voix à l'autre


def tetes_actives(valeur: bool | None = None) -> bool:
    if valeur is not None:
        return valeur
    return os.environ.get("VERBATIM_TETES", "0") == "1"


def fix_boundaries(audio, labelled, embedding_model: Path, margin: float = 0.04, embed=None, tetes: bool | None = None):
    """Vérifie, à chaque changement de voix tombé au milieu d'une phrase, à qui appartiennent
    les mots en litige, en comparant leur empreinte vocale à celle de chaque intervenant."""
    import numpy as np
    import sherpa_onnx

    hyps = boundary_hypotheses(labelled, tetes=tetes_actives(tetes))
    if not hyps:
        return labelled
    if embed is None:
        embed = make_embedder(audio, embedding_model)

    # empreinte de chaque intervenant : ses plus longs passages (hors zones en litige)
    runs: dict[str, list[tuple[float, float]]] = {}
    i = 0
    while i < len(labelled):
        j = i
        while j + 1 < len(labelled) and labelled[j + 1][1] == labelled[i][1]:
            j += 1
        a, b = labelled[i][0].start, labelled[j][0].end
        if j - i >= 2:
            a2 = labelled[min(j, i + 2)][0].start  # on évite les bords, souvent mal attribués
            b2 = labelled[max(i, j - 2)][0].end
            if b2 - a2 >= 1.5:
                runs.setdefault(labelled[i][1], []).append((a2, b2))
        i = j + 1
    centroids = {}
    for spk, spans in runs.items():
        vecs = [v for v in (embed(a, b) for a, b in sorted(spans, key=lambda s: s[0] - s[1])[:8]) if v is not None]
        if vecs:
            c = np.mean(vecs, axis=0)
            centroids[spk] = c / (np.linalg.norm(c) + 1e-9)
    result = list(labelled)
    moved = 0
    for h in hyps:
        A, B = h["avant"], h["apres"]
        if A not in centroids or B not in centroids:
            continue
        best = None
        for key, target in (("fin_a", B), ("debut_b", A)):
            span = h[key]
            if not span:
                continue
            lo, hi = span
            v = embed(result[lo][0].start, result[hi - 1][0].end)
            if v is None:
                continue
            other = A if target == B else B
            gain = float(v @ centroids[target] - v @ centroids[other])
            if h.get("net"):
                if os.environ.get("VERBATIM_TETES_JOURNAL") == "1":
                    log(f"Phrase {key} {_clock(result[lo][0].start)} ({result[hi - 1][0].end - result[lo][0].start:.1f} s) "
                        f"« {''.join(w.text for w, _ in result[lo:hi]).strip()[:60]} » : écart {gain:+.3f}")
                if gain <= TETES_MARGE:
                    continue
            if gain > margin and (best is None or gain > best[0]):
                best = (gain, lo, hi, target)
        if best:
            _, lo, hi, target = best
            for k in range(lo, hi):
                result[k] = (result[k][0], target)
            moved += 1
    if moved:
        log(f"Changements d'intervenant recalés sur une fin de phrase : {moved} sur {len(hyps)} vérifiés")
    return result


def _rediarize(job: Job, progress: Progress) -> Project:
    """Refait la séparation des intervenants d'une transcription existante, sans retranscrire.
    Les corrections de texte sont conservées."""
    started = time.monotonic()
    old = job.project
    progress("Lecture de l'enregistrement…", -1)
    audio = load_audio(old.audio_path)
    segments = diarize(audio, job.settings, progress, job)
    words: list[Word] = []
    for turn in old.turns:
        if turn.words_match_text():
            words.extend(Word(w.start, w.end, w.text if w.text[:1].isspace() else " " + w.text, w.prob) for w in turn.words)
        else:  # réplique corrigée à la main : gardée d'un seul bloc
            words.append(Word(turn.start, turn.end, " " + turn.text.strip()))
    turns = _turns(audio, words, segments, job)
    number_speakers(turns)
    project = Project(audio_path=old.audio_path, language=old.language, turns=turns, duration=old.duration)
    project.speakers = {sid: default_speaker_name(sid) for sid in project.speaker_ids()}
    progress(f"Terminé en {_clock(time.monotonic() - started)}.", 1.0)
    log(f"Nouvelle séparation : {len(project.speaker_ids())} intervenant(s), {len(turns)} répliques")
    return project
