"""Essai automatique de l'interface (utilisé par les tests sur Windows) : ouvre une
transcription, fait des captures d'écran et vérifie les opérations de l'éditeur,
la bibliothèque par personne, les thèmes, les exports pour le livre et la voix renforcée."""
from __future__ import annotations

import json
import os
import time
import traceback
from pathlib import Path

import numpy as np
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QTimer
from PySide6.QtWidgets import QApplication, QPushButton

from .. import engine
from ..exporters import EXPORTERS
from ..model import Project


def run_ui_check(project_path: str, outdir: str) -> int:
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    from . import theme
    from .app import MainWindow
    from .dialogs import (
        BookExportDialog, ExportOptionsDialog, FindReplaceDialog, QueueDialog, SpeakersDialog, TranscribeDialog,
    )

    theme.load_fonts()
    app.setStyleSheet(theme.stylesheet())
    results: list[tuple[str, bool, str]] = []

    def check(name: str, ok, detail: str = "") -> None:
        results.append((name, bool(ok), detail))
        print(("OK   " if ok else "ÉCHEC") + f"  {name}  {detail}", flush=True)

    import faulthandler

    faulthandler.dump_traceback_later(780, exit=True)  # en cas de blocage : où, et on s'arrête

    def pump(ms: int = 300) -> None:
        loop_end = QTimer()
        loop_end.setSingleShot(True)
        loop_end.start(ms)
        while loop_end.isActive():
            app.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def shot(widget, name: str) -> None:
        pump(250)
        widget.grab().save(str(out / f"{name}.png"))

    work = out / "copie.scrib"
    Project.load(project_path).save(work)  # recalcule le chemin relatif vers l'audio
    # Les fenêtres de message bloqueraient l'essai automatique : réponses automatiques.
    from PySide6.QtWidgets import QMessageBox

    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
    QMessageBox.warning = staticmethod(lambda *a, **k: results.append(("message d'erreur affiché", False, str(a[2:3]))) or QMessageBox.Ok)
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    _audio = Project.load(project_path).audio_path
    original_mtime = Path(_audio).stat().st_mtime if _audio and Path(_audio).exists() else 0
    original_size = Path(_audio).stat().st_size if _audio and Path(_audio).exists() else 0
    try:
        window = MainWindow()
        window.resize(1440, 900)
        window.show()
        check("polices chargées", theme.title_family() and theme.mono_family(),
              f"titres : {theme.title_family()}, chiffres : {theme.mono_family()}")
        shot(window, "01-accueil")

        # Bibliothèque : une personne, une séance rangée chez elle (on retire celles d'un essai précédent interrompu)
        for old in [q for q in window.library.persons if q.name == "Jeanne Martin"]:
            window.library.remove_person(old.id)
        person = window.library.add_person("Jeanne Martin")
        window.library.add_session(person.id, str(work))
        window.show_person(person.id)
        check("fiche de la personne", window.stack.currentWidget() is window.person_page
              and window.person_page.person is person)
        shot(window, "02-personne")
        window.home.refresh()

        window.open_project(str(work))
        check("ouverture du projet", window.project is not None and len(window.editor.cards) == len(window.project.turns),
              f"{len(window.editor.cards)} cartes")
        check("séance rangée chez la personne", "Jeanne Martin" in window.editor_page.status.text(),
              window.editor_page.status.text())
        shot(window, "03-editeur")

        p = window.project
        # Cacher un intervenant dans l'éditeur, puis le réafficher (rien n'est supprimé)
        ids = p.speaker_ids()
        if len(ids) > 1:
            sid = ids[0]
            n_turns = len(p.turns)
            eye = [b for b in window.editor_page.findChildren(QPushButton)
                   if b.accessibleName() == f"Cacher {p.speaker_name(sid)}"]
            if eye:
                eye[0].click()
            pump(200)
            cards = window.editor.cards
            caches = all(c.isHidden() == (c.turn.speaker == sid) for c in cards)
            shot(window, "03b-intervenant-cache")
            reveal = [b for b in window.editor_page.findChildren(QPushButton)
                      if b.accessibleName() == f"Réafficher {p.speaker_name(sid)}"]
            if reveal:
                reveal[0].click()
            pump(200)
            remis = not window.editor.hidden_speakers and not any(c.isHidden() for c in window.editor.cards)
            check("cacher puis réafficher un intervenant", bool(eye) and caches and bool(reveal) and remis
                  and len(p.turns) == n_turns, f"bouton={bool(eye)} caché={caches} réaffiché={remis}")

        # Montage audio : couper un intervenant, musique de fond en boucle, export WAV et MP3
        if len(p.speaker_ids()) > 1 and p.audio_path and Path(p.audio_path).exists():
            import numpy as np

            from .. import montage as M
            from ..nettoyage.flux import write_wav
            from .montage import MontageDialog

            tt = np.arange(int(4 * 44100)) / 44100
            musique = out / "musique-essai.wav"
            write_wav(musique, (0.3 * np.sin(2 * np.pi * 220 * tt) * np.sin(np.pi * tt / 4)).astype(np.float32), 44100)
            md = MontageDialog(window, p)
            md.show()
            pump(300)
            sid = p.speaker_ids()[0]
            md.combos[sid].setCurrentIndex(list(M.ACTIONS).index(M.COUPER))
            md.add_piste(str(musique))
            for _ in range(300):
                pump(100)
                if str(musique) in md.sons or os.path.abspath(str(musique)) in md.sons:
                    break
            pump(300)
            shot(md, "30-montage")
            mtg = M.Montage.from_dict(p.montage)
            saved = mtg.action(sid) == M.COUPER and len(mtg.pistes) == 1 and mtg.pistes[0].clips[0].boucle
            wav_out = out / "montage-essai.wav"
            for f in (wav_out, out / "montage-essai.mp3"):
                f.unlink(missing_ok=True)
            md.export_to(str(wav_out), quiet=True)
            for _ in range(1200):
                pump(100)
                if wav_out.exists() and not (md.task and md.task.isRunning()):
                    break
            ok_wav = wav_out.exists()
            detail = ""
            if ok_wav:
                raw = wav_out.read_bytes()
                frames = (len(raw) - 44) // 4
                data = np.frombuffer(raw[44:44 + frames * 4], "<i2").reshape(-1, 2)
                duree = frames / 44100
                coupe = M.plan(p.turns, mtg, md.duree_source).duree
                ok_wav = abs(duree - coupe) < 0.5 and duree < md.duree_source - 0.3 and np.abs(data).max() > 1000
                detail = f"{duree:.1f} s (entretien {md.duree_source:.1f} s, attendu {coupe:.1f} s)"
            check("montage : couper un intervenant + musique en boucle + export WAV", saved and ok_wav, detail)
            mp3 = out / "montage-essai.mp3"
            md.export_to(str(mp3), quiet=True)
            for _ in range(600):
                pump(100)
                if mp3.exists() and not (md.task and md.task.isRunning()):
                    break
            check("montage : export MP3", mp3.exists() and mp3.stat().st_size > 10000,
                  f"{mp3.stat().st_size if mp3.exists() else 0} octets")
            from .creation_musique import CreationMusiqueDialog

            cm = CreationMusiqueDialog(md, 60.0)
            cm.show()
            pump(300)
            shot(cm, "31-creer-musique")
            check("création de musique : fenêtre (installation proposée)", cm.pages.currentIndex() in (0, 1)
                  and cm.description().startswith("soft nostalgic"), cm.description()[:40])
            cm.reject()
            md.accept()
            pump(200)
            p.montage = {}
            check("montage : l'original est intact", Path(p.audio_path).stat().st_size == original_size)
        if len(p.turns) > 1:
            window.editor.cards[1].time_btn.click()
            pump(1500)
            window.player.pause()
            from PySide6.QtMultimedia import QMediaDevices

            sound = bool(QMediaDevices.audioOutputs())
            moved = window.player.position() >= p.turns[1].start - 0.5
            check("lecture depuis une réplique", moved or not sound,
                  f"position {window.player.position():.2f} s, réplique à {p.turns[1].start:.2f} s"
                  + ("" if sound else " (pas de carte son sur la machine de test)"))
            window.editor.set_time(p.turns[1].start + 0.01)
            check("réplique en cours surlignée", window.editor.cards[1].property("active") is True)

        # Forme d'onde (calculée en arrière-plan)
        deadline = time.time() + 30
        while window.player.wave.peaks is None and time.time() < deadline:
            pump(200)
        check("forme d'onde", window.player.wave.peaks is not None and len(window.player.wave.peaks) > 10)
        shot(window, "04-lecture")

        # Thèmes, étoile, note, filtre
        card0 = window.editor.cards[0]
        card0.toggle_tag("Enfance")
        card0.star_btn.setChecked(True)
        p.turns[0].note = "À vérifier avec sa fille"
        card0.refresh_tags()
        if len(p.turns) > 2:
            window.editor.cards[2].toggle_tag("Enfance")
        pump()
        tagged = sum(1 for t in p.turns if "Enfance" in t.tags)
        check("thème et citation sur un passage", "Enfance" in p.turns[0].tags and p.turns[0].star and window.dirty)
        window.editor_page._filter("Enfance", False)
        pump()
        visible = sum(1 for c in window.editor.cards if c.isVisibleTo(window.editor))
        check("filtre par thème", visible == tagged, f"{visible} passages affichés, {tagged} attendus")
        shot(window, "05-filtre-theme")
        window.editor_page._filter(None, False)
        pump()
        check("tout afficher", all(c.isVisibleTo(window.editor) for c in window.editor.cards))

        # Intervenants : renommer
        dlg = SpeakersDialog(p, window)
        dlg.show()
        first = p.speaker_ids()[0]
        dlg.names[first].setText("Marie")
        shot(dlg, "06-intervenants")
        dlg._apply()
        window.editor.refresh_speakers()
        window.editor_page.refresh_sidebar()
        shown = [c.speaker_btn.text() for c in window.editor.cards if c.turn.speaker == first]
        check("renommer un intervenant", p.speaker_name(first) == "Marie" and shown and all(t == "Marie" for t in shown))

        # Couper puis fusionner (les thèmes restent)
        n = len(p.turns)
        text0 = p.turns[0].text
        cut = len(text0) // 2
        cut = text0.find(" ", cut) if " " in text0[cut:] else cut
        window.editor.split_turn(0, cut)
        pump()
        check("couper une réplique", len(p.turns) == n + 1 and len(window.editor.cards) == n + 1, f"{n} -> {len(p.turns)}")
        window.editor.merge_with_next(0)
        pump()
        check("fusionner deux répliques", len(p.turns) == n and p.turns[0].text.split() == text0.split()
              and "Enfance" in p.turns[0].tags and p.turns[0].star)

        card = window.editor.cards[0]
        card.text.setPlainText(card.text.toPlainText() + " [corrigé]")
        check("corriger le texte", p.turns[0].text.endswith("[corrigé]") and window.dirty)
        n_rep = window.editor.replace_all("[corrigé]", "[vérifié]")
        check("rechercher et remplacer", n_rep == 1 and p.turns[0].text.endswith("[vérifié]"))

        if len(p.speaker_ids()) > 1 and len(p.turns) > 1:
            other = [s for s in p.speaker_ids() if s != p.turns[1].speaker][0]
            window.editor.set_speaker(1, other)
            check("changer l'intervenant d'une réplique", p.turns[1].speaker == other)

        if len(p.turns) > 2:
            n_before = len(p.turns)
            t0 = p.turns[0].text
            cut = t0.rfind(" ", 0, max(1, len(t0) - 3))
            tail = t0[cut:].strip() if cut > 0 else ""
            window.editor.move_tail(0, cut if cut > 0 else len(t0))
            pump()
            ok = tail and p.turns[1].text.startswith(tail) and len(p.turns) == n_before
            window.editor.move_head(1, len(tail))
            pump()
            check("déplacer du texte vers la réplique voisine (Alt+↓ / Alt+↑)",
                  ok and p.turns[0].text.split() == t0.split() and len(p.turns) == n_before, tail)

        # Mots à vérifier : soulignés, F3 les sélectionne, F4 les valide
        tw = next((t for t in p.turns if len(t.words) > 3 and t.words_match_text()), None)
        if tw is not None:
            for t in p.turns:
                for w in t.words:
                    w.prob = 1.0
            tw.words[2].prob = 0.2
            ti = p.turns.index(tw)
            window.editor.cards[ti].highlighter.rehighlight()
            window.editor_page.refresh_doubt()
            n1 = window.editor.doubtful_count()
            window.editor.cards[0].text.setFocus()
            window._doubt("next")
            pump(400)
            sel = window.editor.cards[ti].text.textCursor().selectedText()
            window.player.pause()
            check("mot à vérifier : F3 le trouve et le sélectionne", n1 == 1 and sel == tw.words[2].text.strip(),
                  f"{n1} mot, sélection « {sel} »")
            shot(window, "23-mot-a-verifier")
            window._doubt("ok")
            pump(300)
            window.player.pause()
            check("mot à vérifier : F4 le valide", window.editor.doubtful_count() == 0 and
                  window.editor_page.doubt_count.text() == "0")
            # correction d'un mot douteux : il n'est plus signalé, les autres mots gardent leur heure
            tw.words[1].prob = 0.2
            card = window.editor.cards[ti]
            card.highlighter.rehighlight()
            from ..model import mots_douteux

            _a, _b, _w = mots_douteux(tw)[0]
            start_next = tw.words[2].start
            txt = card.text.toPlainText()
            card.text.setPlainText(txt[:_b] + "x" + txt[_b:])
            pump()
            check("mot corrigé : vérifié, mots toujours alignés", window.editor.doubtful_count() == 0 and
                  tw.words_match_text() and tw.words[2].start == start_next)

        # [inaudible] à l'heure de lecture, retrouvé avec F3
        window.player.seek(5.0)
        pump(300)
        c0 = window.editor.cards[0]
        c0.text.setFocus()
        cur = c0.text.textCursor()
        cur.setPosition(len(c0.text.toPlainText()))
        c0.text.setTextCursor(cur)
        window.insert_inaudible()
        pump()
        has_marker = "[inaudible 00:00:05]" in p.turns[0].text
        window.editor.cards[min(2, len(p.turns) - 1)].text.setFocus()
        window._doubt("prev")
        pump(300)
        window.player.pause()
        sel = window.editor.cards[0].text.textCursor().selectedText()
        check("[inaudible] inséré à l'heure de lecture et retrouvé (Maj+F3)", has_marker and sel.startswith("[inaudible"),
              f"« {sel} »")
        # Réécouter la réplique, ralenti
        window.editor.cards[0].text.setFocus()
        window.replay_turn()
        pump(300)
        window.player.pause()
        window.toggle_slow()
        slow = window.player.speed.currentData() == 0.75
        window.toggle_slow()
        pc = getattr(window.player.player, "pitchCompensation", lambda: None)()
        check("ralenti × 0,75 et retour", slow and window.player.speed.currentData() == 1.0,
              f"compensation de la hauteur de voix : {pc}")
        # Orthographe française
        from ..orthographe import instance as ortho

        o = ortho()
        if o is None:
            check("orthographe française", False, "dictionnaire indisponible")
        else:
            txt = "Ma famile était traditionnelle, à Moustiers [inaudible 0:09:35] avec ma grand-mère"
            fautes = [txt[a:b] for a, b in o.fautes(txt)]
            check("orthographe française : faute repérée et suggestion", fautes == ["famile"] and "famille" in o.suggestions("famile"),
                  f"fautes {fautes}, suggestions {o.suggestions('famile')}")
            window.editor.set_spellcheck(True)
        # Raccourci personnalisé et pédale « maintenir pour écouter »
        from PySide6.QtGui import QKeyEvent, QKeySequence

        window.settings.setValue("raccourcis/reecouter", "F9")
        window.settings.setValue("raccourcis/maintien", "F10")
        window.apply_shortcuts()
        ok_key = window._sid_shortcuts["reecouter"].key().toString() == "F9" and "F9" in window._sid_actions["reecouter:menu"].text()
        press = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key_F10, Qt.NoModifier)
        consumed = window.eventFilter(window.editor, press)
        pump(200)
        release = QKeyEvent(QKeyEvent.Type.KeyRelease, Qt.Key_F10, Qt.NoModifier)
        window.eventFilter(window.editor, release)
        pump(200)
        window.settings.remove("raccourcis/reecouter")
        window.settings.remove("raccourcis/maintien")
        window.apply_shortcuts()
        check("raccourci personnalisé et pédale « maintenir pour écouter »", ok_key and consumed and
              window._sid_shortcuts["reecouter"].key().toString() == "F5")
        from .raccourcis import PersonnaliserDialog

        pd = PersonnaliserDialog(window)
        pd.show()
        shot(pd, "24-personnaliser-raccourcis")
        pd.close()

        # Annuler / rétablir pour toute la séance
        n_before = len(p.turns)
        text_before = p.turns[0].text
        window.editor.split_turn(0, max(1, len(text_before) // 2))
        pump()
        split_ok = len(p.turns) == n_before + 1
        window._undo(False)
        pump()
        undo_ok = len(p.turns) == n_before and p.turns[0].text == text_before
        window._undo(True)
        pump()
        redo_ok = len(p.turns) == n_before + 1
        window._undo(False)
        pump()
        check("annuler / rétablir une coupe (Ctrl+Z / Ctrl+Y)", split_ok and undo_ok and redo_ok and len(p.turns) == n_before)
        card = window.editor.cards[0]
        card.text.setPlainText(text_before + " [essai]")
        pump()
        window._undo(False)
        pump()
        check("annuler une frappe", p.turns[0].text == text_before, p.turns[0].text[-30:])

        window.save()
        again = Project.load(work)
        check("enregistrer et rouvrir", again.turns[0].text == p.turns[0].text and again.speakers == p.speakers
              and again.turns[0].tags == p.turns[0].tags and again.turns[0].note == p.turns[0].note)

        # Recherche dans tous les entretiens
        word = next((w for t in p.turns for w in t.text.split() if len(w.strip(".,;:!?")) > 5), "vérifié").strip(".,;:!?")
        window.go_home()
        window.home.search.setText(word)
        window.home._run_search()
        hits = window.library.search(word)
        check("recherche dans tous les entretiens", hits and hits[0].person and hits[0].person.name == "Jeanne Martin",
              f"« {word} » : {len(hits)} passage(s)")
        shot(window, "07-recherche")
        if hits:
            window.open_hit(hits[0])
            pump(400)
            check("ouvrir un résultat de recherche", window.stack.currentWidget() is window.editor_page)

        # Exports classiques
        for suffix, (label, func) in EXPORTERS.items():
            target = out / f"export{suffix}"
            func(p, target)
            check(f"export {label}", target.exists() and target.stat().st_size > 0, f"{target.stat().st_size} octets")

        # Exports pour le livre
        from ..book import Session, export_manuscript, export_quotes, export_themes, guess_narrators

        sessions = [Session(path, proj) for path, proj in window.library.load_sessions(person)]
        check("séances de la personne", len(sessions) == 1)
        narrators = guess_narrators(sessions)
        target = out / "livre-manuscrit.docx"
        export_manuscript(sessions, target, "Jeanne Martin", narrators, "titles", True)
        check("export manuscrit", target.exists() and target.stat().st_size > 0, f"narratrice : {', '.join(narrators)}")
        target = out / "livre-themes.docx"
        export_themes(sessions, target, "Jeanne Martin", None, True)
        check("export par thème", target.exists() and target.stat().st_size > 0)
        target = out / "livre-citations.docx"
        count = export_quotes(sessions, target, "Jeanne Martin", True)
        check("export des citations", target.exists() and count >= 1, f"{count} citation(s)")
        for kind in ("manuscript", "themes", "quotes"):
            bd = BookExportDialog(kind, sessions, window.library.themes, window)
            bd.show()
            shot(bd, f"08-livre-{kind}")
            check(f"options d'export {kind}", isinstance(bd.options(), dict))
            bd.close()

        # Nettoyage audio : analyse, préécoute avant / après, application, bascule du lecteur, retour à l'original
        if p.audio_path:
            from .nettoyage import ModulesDialog, NettoyageDialog

            md = ModulesDialog(window)
            md.show()
            shot(md, "15-modules-ia")
            md.close()

            def wait_task(dlg, limit=300):
                end_at = time.time() + limit
                pump(300)
                while dlg.task is not None and time.time() < end_at:
                    pump(200)
                return dlg.task is None

            p = window.project  # le projet affiché (rouvert depuis la recherche)
            nd = NettoyageDialog(p, 2.0, window)
            applied = []
            nd.applied.connect(lambda c: (applied.append(c), window._cleaning_applied(c)))
            nd.reverted.connect(window._cleaning_reverted)
            nd.show()
            check("nettoyage : analyse", wait_task(nd) and nd.analyse is not None,
                  nd.auto_text.text()[:200])
            shot(nd, "16-nettoyage-auto")
            nd.mode.set_value("perso")
            nd._mode_change("perso")
            nd.preset.set_value("intensif")
            nd._preset_change("intensif")
            check("nettoyage : avertissement Intensif", nd.warning.isVisibleTo(nd) and nd.slider.value() == 85)
            nd.preset.set_value("equilibre")
            nd._preset_change("equilibre")
            shot(nd, "17-nettoyage-perso")
            started = time.time()
            nd.preecouter()
            ok = wait_task(nd) and bool(nd.apercu)
            detail = ""
            if ok:
                from ..nettoyage.flux import read_wav

                a_, _ = read_wav(nd.apercu["avant"])
                b_, _ = read_wav(nd.apercu["apres"])
                ok = len(a_) == len(b_) and len(b_) > 0
                detail = f"{len(a_) / 48000:.1f} s avant / {len(b_) / 48000:.1f} s après, {time.time() - started:.1f} s, moteur {nd.apercu['moteur']}"
            check("nettoyage : préécoute avant / après de même durée", ok, detail)
            nd._ab_change("avant")
            pump(300)
            nd._ab_change("apres")
            nd.player.stop()
            shot(nd, "18-nettoyage-preecoute")
            started = time.time()
            nd.appliquer()
            ok = wait_task(nd, 600) and bool(applied) and window.cleaned_path() is not None
            check("nettoyage : application à tout l'enregistrement", ok,
                  f"{time.time() - started:.1f} s, moteur {applied[0]['moteur'] if applied else '?'}")
            check("original intact", Path(p.audio_path).stat().st_mtime == original_mtime and
                  Path(p.audio_path).stat().st_size == original_size)
            window.save()
            check("nettoyage gardé dans le projet", bool(Project.load(window.project_path).cleaning.get("fichier")),
                  str(window.project_path))
            pump(800)
            check("lecteur : audio nettoyé", window.player.enhance.isChecked() and
                  "nettoy" in window.player.player.source().toLocalFile(), window.player.player.source().toLocalFile())
            shot(window, "19-lecteur-nettoye")
            window.player.enhance.setChecked(False)
            pump(500)
            check("lecteur : retour à l'original", window.player.player.source().toLocalFile().lower().endswith(
                Path(p.audio_path).name.lower()))
            # nouveau nettoyage pendant que la version précédente est ouverte dans le lecteur
            window.player.enhance.setChecked(True)
            pump(500)
            first = window.cleaned_path()
            nd.preset.set_value("leger")
            nd._preset_change("leger")
            applied.clear()
            nd.appliquer()
            ok = wait_task(nd, 600) and bool(applied) and window.cleaned_path() not in (None, first)
            pump(2500)
            check("nettoyage refait pendant l'écoute de l'ancien", ok and not Path(first).exists(),
                  f"ancien supprimé : {not Path(first).exists()}")
            target = out / "audio-nettoye.wav"
            import shutil

            shutil.copyfile(window.cleaned_path(), target)
            check("export audio nettoyé", target.stat().st_size > 1000)
            # Passage atténué à la main (Ctrl+K / glisser sur la forme d'onde)
            from .nettoyage import AttenuationDialog

            ad = AttenuationDialog(p, 1.0, 4.0, window.player, window)
            ad.show()
            end_at = time.time() + 60
            while ad.task is not None and time.time() < end_at:
                pump(200)
            pump(300)
            shot(ad, "20-attenuer-passage")
            ad.zones = [(1.5, 2.5)]
            ad.accept()
            window.apply_zones([list(z) for z in p.attenuations] + [[1.5, 2.5]])
            end_at = time.time() + 120
            while p.attenuations != [[1.5, 2.5]] and time.time() < end_at:
                pump(200)
            pump(1500)
            ok = p.attenuations == [[1.5, 2.5]] and window.cleaned_path() is not None
            detail = ""
            if ok:
                from ..nettoyage.flux import read_wav

                y, sr_ = read_wav(window.cleaned_path())
                inside = float(np.sqrt(np.mean(y[int(1.7 * sr_):int(2.3 * sr_)] ** 2)))
                before = float(np.sqrt(np.mean(y[int(0.6 * sr_):int(1.3 * sr_)] ** 2)))
                ok = inside < 0.05 * max(before, 1e-4) or inside < 1e-3
                detail = f"niveau dans le passage {inside:.5f}, avant {before:.5f}, durée {len(y) / sr_:.1f} s"
            check("passage atténué à la main", ok, detail)
            check("passage gardé dans le projet", Project.load(window.project_path).attenuations == [[1.5, 2.5]])
            check("passage affiché sur la forme d'onde", window.player.wave.zones == [[1.5, 2.5]])
            shot(window, "21-passage-attenue")
            window.apply_zones([])
            end_at = time.time() + 60
            while p.attenuations and time.time() < end_at:
                pump(200)
            pump(800)
            check("passage rétabli", not p.attenuations and window.player.wave.zones == [])
            nd.revenir()
            pump(300)
            check("revenir à l'original", not p.cleaning and window.cleaned_path() is None)
            nd.reject()

        # Autres fenêtres (captures)
        td = TranscribeDialog(p.audio_path or "entretien.mp3", window, engine.Settings(), window.library, person.id)
        td.show()
        shot(td, "09-reglages-transcription")
        td.close()
        qd = QueueDialog(window.library, engine.Settings(), window, [p.audio_path or "entretien.mp3"], person.id)
        qd.show()
        check("file d'attente de nuit", qd.table.rowCount() == 1)
        shot(qd, "10-file-attente")
        qd.close()
        from .raccourcis import RaccourcisDialog

        rd = RaccourcisDialog(window, {sid: window.raccourci(sid) for sid in window.RACCOURCIS_DEFAUT})
        rd.show()
        shot(rd, "22-raccourcis")
        total = rd.visibles()
        rd.search.setText("atténuer")
        pump()
        check("lexique des raccourcis (avec filtre)", total > 20 and 0 < rd.visibles() < total, f"{total} raccourcis, {rd.visibles()} pour « atténuer »")
        rd.close()
        fd = FindReplaceDialog(window.editor, window)
        fd.show()
        shot(fd, "11-rechercher")
        fd.close()
        ed = ExportOptionsDialog(".srt", window)
        ed.show()
        shot(ed, "12-export")
        ed.close()
        window.go_home()
        shot(window, "13-accueil-bibliotheque")

        if os.environ.get("VERBATIM_UI_TRANSCRIBE") and p.audio_path:
            from .dialogs import ProgressDialog

            job = engine.Job(p.audio_path, engine.Settings(language=p.language or "fr", quality="rapide"))
            progress = ProgressDialog(job, window)
            QTimer.singleShot(8000, lambda: progress.isVisible() and progress.grab().save(str(out / "14-progression.png")))
            progress.exec()
            ok = progress.project is not None and len(progress.project.turns) > 0
            check("transcription depuis l'interface", ok,
                  progress.error or f"{len(progress.project.turns)} répliques" if progress.project else (progress.error or ""))
        # Retirer une séance du logiciel : elle disparaît des listes, le fichier reste sur l'ordinateur
        target = window.project_path or str(work)
        window._remember(target)
        window.library.add_session(person.id, target)
        window.forget(target, ask=False)
        pump(300)
        gone = all(os.path.normcase(os.path.abspath(x)) != os.path.normcase(os.path.abspath(target)) for x in window._recent())
        check("retirer une séance du logiciel (le fichier reste)", gone and Path(target).exists()
              and window.library.person_of(target) is None and window.project is None)
        window.library.remove_person(person.id)
        window.dirty = False
        window.close()
    except Exception:
        check("aucune erreur pendant l'essai", False, traceback.format_exc())

    report = [{"essai": n, "ok": ok, "detail": d} for n, ok, d in results]
    (out / "ui-check.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    faulthandler.cancel_dump_traceback_later()
    return 0 if results and all(ok for _, ok, _ in results) else 1
