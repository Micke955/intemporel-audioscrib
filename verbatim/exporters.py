"""Exports : Word (.docx), texte (.txt), sous-titres (.srt, .vtt)."""
from __future__ import annotations

from pathlib import Path

from .model import Project, format_time
from .subtitles import build_cues, to_srt, to_vtt


def export_txt(project: Project, path: str | Path, timestamps: bool = True) -> None:
    lines = []
    for turn in project.turns:
        stamp = f"[{format_time(turn.start)}] " if timestamps else ""
        lines.append(f"{stamp}{project.speaker_name(turn.speaker)} : {turn.text}")
    Path(path).write_text("\n\n".join(lines) + "\n", encoding="utf-8-sig")


def export_srt(project: Project, path: str | Path, speaker_names: bool = False) -> None:
    Path(path).write_text(to_srt(build_cues(project, speaker_names)), encoding="utf-8-sig")


def export_vtt(project: Project, path: str | Path, speaker_names: bool = False) -> None:
    Path(path).write_text(to_vtt(build_cues(project, speaker_names)), encoding="utf-8")


def export_docx(project: Project, path: str | Path, timestamps: bool = True, title: str | None = None) -> None:
    from docx import Document
    from docx.shared import Pt, RGBColor

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)

    heading = title or (Path(project.audio_path).stem if project.audio_path else "Transcription")
    doc.add_heading(heading, level=1)
    info = doc.add_paragraph()
    names = ", ".join(project.speaker_name(s) for s in project.speaker_ids())
    run = info.add_run(f"Durée : {format_time(project.duration)}   ·   Intervenants : {names}")
    run.italic = True
    run.font.color.rgb = RGBColor(0x57, 0x60, 0x6A)

    for turn in project.turns:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(8)
        if timestamps:
            stamp = p.add_run(f"[{format_time(turn.start)}] ")
            stamp.font.color.rgb = RGBColor(0x8C, 0x95, 0x9F)
            stamp.font.size = Pt(9)
        color = project.speaker_color(turn.speaker, document=True).lstrip("#")
        who = p.add_run(f"{project.speaker_name(turn.speaker)} : ")
        who.bold = True
        who.font.color.rgb = RGBColor.from_string(color.upper())
        p.add_run(turn.text)
    doc.save(str(path))


EXPORTERS = {
    ".docx": ("Document Word", export_docx),
    ".txt": ("Texte", export_txt),
    ".srt": ("Sous-titres SRT", export_srt),
    ".vtt": ("Sous-titres WebVTT", export_vtt),
}
