import pytest

pytest.importorskip("spellchecker")

from verbatim.orthographe import Orthographe  # noqa: E402


def test_fautes_et_suggestions(tmp_path):
    o = Orthographe(tmp_path / "perso.txt")
    texte = "Ma famile était traditionnelle, l'école de Moustiers [inaudible 0:09:35] grand-mère"
    fautes = [texte[a:b] for a, b in o.fautes(texte)]
    assert fautes == ["famile"]               # noms propres, marqueurs et mots composés ignorés
    assert "famille" in o.suggestions("famile")
    o.ajouter("famile")
    assert o.fautes(texte) == []
    assert "famile" in (tmp_path / "perso.txt").read_text(encoding="utf-8")
