"""Point d'entrée : sans argument, ouvre le logiciel. Commandes pour les tests automatiques :

  verbatim transcribe AUDIO [--out PROJET] [--speakers N] [--quality rapide|equilibre|precis] [--language fr]
  verbatim export PROJET FICHIER(.docx|.txt|.srt|.vtt)
  verbatim ui-check PROJET DOSSIER     (captures d'écran et essai de l'éditeur)
  verbatim modules [--installer ID|tout]
  verbatim nettoyer AUDIO --out SORTIE.wav [--mode perso|auto] [--preset leger|equilibre|intensif]
                   [--moteur auto|deepfilternet3|dpdfnet|classique] [--debut S --duree S]
"""
from __future__ import annotations

import argparse
import json
import os
import sys


def _console_progress(text: str, value: float) -> None:
    pct = "  …" if value < 0 else f"{value * 100:5.1f} %"
    print(f"[{pct}] {text}", flush=True)


def cmd_transcribe(args) -> int:
    from . import engine
    from .model import PROJECT_SUFFIX

    settings = engine.Settings(language=args.language, quality=args.quality, num_speakers=args.speakers, threshold=args.threshold)
    project = engine.run(engine.Job(args.audio, settings), _console_progress)
    out = args.out or os.path.splitext(args.audio)[0] + PROJECT_SUFFIX
    project.save(out)
    summary = {
        "projet": out,
        "langue": project.language,
        "duree": round(project.duration, 1),
        "intervenants": project.speaker_ids(),
        "repliques": len(project.turns),
        "apercu": [f"{t.speaker} [{t.start:.1f}-{t.end:.1f}] {t.text}" for t in project.turns[:12]],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


def cmd_rediarize(args) -> int:
    from . import engine
    from .model import Project

    old = Project.load(args.project)
    settings = engine.Settings(language=old.language, num_speakers=args.speakers)
    project = engine.run(engine.Job(old.audio_path, settings, project=old), _console_progress)
    project.save(args.out or args.project)
    print(json.dumps({"intervenants": project.speaker_ids(), "repliques": len(project.turns)}, ensure_ascii=False))
    return 0


def cmd_export(args) -> int:
    from .exporters import EXPORTERS
    from .model import Project

    project = Project.load(args.project)
    suffix = os.path.splitext(args.output)[1].lower()
    EXPORTERS[suffix][1](project, args.output)
    print(f"Exporté : {args.output}")
    return 0


def cmd_ui_check(args) -> int:
    from .gui.uicheck import run_ui_check

    return run_ui_check(args.project, args.outdir)


def cmd_modules(args) -> int:
    from .nettoyage import modeles

    ids = list(modeles.MODULES) if args.installer == ["tout"] else (args.installer or [])
    for mid in ids:
        if modeles.disponible_ici(mid):
            modeles.installer(mid, _console_progress)
    print(json.dumps(modeles.resume(), ensure_ascii=False, indent=1))
    return 0


def cmd_nettoyer(args) -> int:
    from pathlib import Path

    from .nettoyage.analyse import analyser
    from .nettoyage.pipeline import Reglages, choix_automatique, rendre

    r = Reglages(mode=args.mode, moteur=args.moteur)
    r.appliquer_preset(args.preset)
    if args.intensite is not None:
        r.intensite = args.intensite
    if args.ponctuels is not None:
        r.ponctuels = [c for c in args.ponctuels.split(",") if c]
    r.fond = not args.sans_fond
    r.normaliser = not args.sans_normalisation
    entier = args.debut == 0 and args.duree is None
    a = analyser(args.audio, _console_progress, start=args.debut, duree=args.duree)
    texte = ""
    if r.mode == "auto":
        moteur = r.moteur
        r, texte = choix_automatique(a, r)
        r.moteur = moteur
    rendu = rendre(args.audio, r, a, Path(args.out), args.debut, args.duree, _console_progress,
                   origine_analyse=0.0 if entier else args.debut)
    summary = {"sortie": rendu.chemin, "moteur": rendu.moteur, "duree": round(rendu.duree, 2),
               "secondes": round(rendu.secondes, 2), "retard_ms": round(rendu.retard_ms, 2), "note": rendu.note,
               "reglages": r.to_dict(), "automatique": texte, "analyse": a.moteurs,
               "detections": a.detections(), "snr_db": round(a.rapport_signal_bruit(), 1)}
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


def _ensure_streams() -> None:
    """Le logiciel installé n'a pas de console : on redirige les messages vers un journal."""
    if sys.stdout is None or sys.stderr is None:
        target = os.environ.get("VERBATIM_LOG") or os.devnull
        stream = open(target, "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or stream
        sys.stderr = sys.stderr or stream
    for s in (sys.stdout, sys.stderr):  # console Windows : jamais d'arrêt sur un caractère non affichable
        try:
            s.reconfigure(errors="replace")
        except Exception:
            pass


def main(argv: list[str] | None = None) -> int:
    _ensure_streams()
    argv = sys.argv if argv is None else argv
    commands = {"transcribe", "rediarize", "export", "ui-check", "modules", "nettoyer", "--version"}
    if len(argv) > 1 and argv[1] in commands:
        parser = argparse.ArgumentParser(prog="verbatim")
        parser.add_argument("--version", action="store_true")
        sub = parser.add_subparsers(dest="cmd")
        t = sub.add_parser("transcribe")
        t.add_argument("audio")
        t.add_argument("--out")
        t.add_argument("--speakers", type=int, default=0)
        t.add_argument("--threshold", type=float, default=0.5)
        t.add_argument("--quality", default="precis")
        t.add_argument("--language", default="fr")
        r = sub.add_parser("rediarize")
        r.add_argument("project")
        r.add_argument("--speakers", type=int, default=0)
        r.add_argument("--out")
        e = sub.add_parser("export")
        e.add_argument("project")
        e.add_argument("output")
        u = sub.add_parser("ui-check")
        u.add_argument("project")
        u.add_argument("outdir")
        m = sub.add_parser("modules")
        m.add_argument("--installer", nargs="*")
        n = sub.add_parser("nettoyer")
        n.add_argument("audio")
        n.add_argument("--out", required=True)
        n.add_argument("--mode", default="perso")
        n.add_argument("--preset", default="equilibre")
        n.add_argument("--intensite", type=int)
        n.add_argument("--moteur", default="auto")
        n.add_argument("--ponctuels")
        n.add_argument("--sans-fond", action="store_true")
        n.add_argument("--sans-normalisation", action="store_true")
        n.add_argument("--debut", type=float, default=0.0)
        n.add_argument("--duree", type=float)
        args = parser.parse_args(argv[1:])
        if args.version:
            from . import __version__

            print(__version__)
            return 0
        return {"transcribe": cmd_transcribe, "rediarize": cmd_rediarize, "export": cmd_export, "ui-check": cmd_ui_check,
                "modules": cmd_modules, "nettoyer": cmd_nettoyer}[args.cmd](args)

    from .gui.app import run_app

    return run_app(argv)


if __name__ == "__main__":
    sys.exit(main())
