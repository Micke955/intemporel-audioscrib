"""Exports pour écrire un livre à partir des entretiens d'une personne :
manuscrit, passages regroupés par thème, citations marquées d'une étoile."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .cleaning import clean_spoken
from .model import Project, Turn, format_time

QUESTION_MODES = {
    "titles": "Questions en intertitres",
    "italic": "Questions gardées en italique",
    "remove": "Questions supprimées",
}


@dataclass
class Session:
    path: str
    project: Project

    @property
    def title(self) -> str:
        return self.project.display_title()


def speaker_names(sessions: list[Session]) -> list[str]:
    names: list[str] = []
    for s in sessions:
        for sid in s.project.speaker_ids():
            name = s.project.speaker_name(sid)
            if name not in names:
                names.append(name)
    return names


def guess_narrators(sessions: list[Session]) -> set[str]:
    """La personne interrogée est celle qui parle le plus longtemps dans chaque séance."""
    totals: dict[str, float] = {}
    for s in sessions:
        for t in s.project.turns:
            name = s.project.speaker_name(t.speaker)
            totals[name] = totals.get(name, 0.0) + (t.end - t.start)
    if not totals:
        return set()
    return {max(totals, key=totals.get)}


def _doc(title: str, subtitle: str = ""):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor

    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Georgia"
    normal.font.size = Pt(12)
    normal.paragraph_format.space_after = Pt(8)
    normal.paragraph_format.line_spacing = 1.25
    head = doc.add_heading(title, level=0)
    head.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if subtitle:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(subtitle)
        r.italic = True
        r.font.color.rgb = RGBColor(0x6E, 0x77, 0x81)
    return doc


def _text(turn: Turn, clean: bool) -> str:
    return clean_spoken(turn.text) if clean else turn.text.strip()


def _source(session: Session, turn: Turn) -> str:
    return f"{session.title} · {format_time(turn.start)} · {session.project.speaker_name(turn.speaker)}"


def export_manuscript(sessions: list[Session], path: str | Path, title: str, narrators: set[str],
                      questions: str = "titles", clean: bool = True, headings: bool = True) -> int:
    """Texte continu, sans horodatage, avec seulement les paroles de la personne interrogée.
    Renvoie le nombre de paragraphes écrits."""
    from docx.shared import RGBColor

    doc = _doc(title, "Manuscrit de travail établi à partir des entretiens")
    count = 0
    for s in sessions:
        if headings:
            heading = s.title + (f" ({s.project.date})" if s.project.date else "")
            doc.add_heading(heading, level=1)
        paragraph = None
        last_end = -1.0
        for turn in s.project.turns:
            name = s.project.speaker_name(turn.speaker)
            text = _text(turn, clean)
            if not text:
                continue
            if name in narrators:
                # Les répliques qui se suivent sans question forment un même paragraphe.
                if paragraph is not None and turn.start - last_end < 2.5:
                    paragraph.add_run(" " + text)
                else:
                    paragraph = doc.add_paragraph(text)
                    count += 1
                last_end = turn.end
                continue
            paragraph = None
            if questions == "titles" and ("?" in text or len(text) < 140):
                if "?" in text or len(text.split()) > 3:
                    h = doc.add_heading(text, level=3)
                    for run in h.runs:
                        run.font.color.rgb = RGBColor(0x6D, 0x4A, 0xFF)
            elif questions == "italic":
                p = doc.add_paragraph()
                r = p.add_run(f"{name} : {text}")
                r.italic = True
                r.font.color.rgb = RGBColor(0x6E, 0x77, 0x81)
    doc.save(str(path))
    return count


def collect_by_theme(sessions: list[Session], themes: list[str] | None = None) -> dict[str, list[tuple[Session, Turn]]]:
    found: dict[str, list[tuple[Session, Turn]]] = {}
    for s in sessions:
        for turn in s.project.turns:
            for tag in turn.tags:
                if themes is None or tag in themes:
                    found.setdefault(tag, []).append((s, turn))
    if themes:
        return {t: found[t] for t in themes if t in found}
    return found


def export_themes(sessions: list[Session], path: str | Path, title: str, themes: list[str] | None = None,
                  clean: bool = False) -> int:
    """Un chapitre par thème : tous les passages étiquetés, dans l'ordre des séances."""
    from docx.shared import Pt, RGBColor

    doc = _doc(title, "Passages regroupés par thème")
    groups = collect_by_theme(sessions, themes)
    total = 0
    for theme, items in groups.items():
        doc.add_heading(theme, level=1)
        for s, turn in items:
            doc.add_paragraph(_text(turn, clean))
            src = doc.add_paragraph()
            r = src.add_run("— " + _source(s, turn))
            r.font.size = Pt(9)
            r.font.color.rgb = RGBColor(0x8C, 0x95, 0x9F)
            if turn.note:
                n = doc.add_paragraph()
                rn = n.add_run("Note : " + turn.note)
                rn.italic = True
                rn.font.size = Pt(10)
            total += 1
    if not groups:
        doc.add_paragraph("Aucun passage n'a encore de thème. Dans l'éditeur, clique sur « + Thème » sous une réplique.")
    doc.save(str(path))
    return total


def export_quotes(sessions: list[Session], path: str | Path, title: str, clean: bool = False) -> int:
    from docx.shared import Pt, RGBColor

    doc = _doc(title, "Citations à garder")
    total = 0
    for s in sessions:
        for turn in s.project.turns:
            if not turn.star:
                continue
            q = doc.add_paragraph(f"« {_text(turn, clean)} »", style="Quote")
            src = doc.add_paragraph()
            r = src.add_run("— " + _source(s, turn) + (f"  ·  {', '.join(turn.tags)}" if turn.tags else ""))
            r.font.size = Pt(9)
            r.font.color.rgb = RGBColor(0x8C, 0x95, 0x9F)
            total += 1
    if not total:
        doc.add_paragraph("Aucune citation marquée. Dans l'éditeur, clique sur l'étoile d'une réplique.")
    doc.save(str(path))
    return total
