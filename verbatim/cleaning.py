"""Nettoyage léger du texte parlé pour l'écriture (la transcription mot à mot reste intacte)."""
from __future__ import annotations

import re

FILLERS = r"(?:euh+|heu+|euhm|hum+|hmm*|mmh*|hein)"
# « nous nous », « vous vous » sont corrects en français : jamais fusionnés.
KEEP_DOUBLES = {"nous", "vous"}


def clean_spoken(text: str) -> str:
    t = " " + text + " "
    # hésitations (« euh », « hum »…), avec la virgule ou les points de suspension qui les suivent
    t = re.sub(rf"(?i)(?<![\w'’-]){FILLERS}(?![\w'’-])\s*(?:\.\.\.|…|,)?", " ", t)
    # mots répétés : « je je pense » -> « je pense » (sauf nous nous / vous vous)
    def dedupe(m: re.Match) -> str:
        word = m.group(1)
        return m.group(0) if word.lower() in KEEP_DOUBLES else word
    t = re.sub(r"(?i)\b([\w'’]+)(?:[ ,]+\1\b)+", dedupe, t)
    # ponctuation et espaces
    t = re.sub(r"\s+([,.])", r"\1", t)
    t = re.sub(r",\s*([.?!…])", r"\1", t)
    t = re.sub(r"([.?!…])\s*,", r"\1", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    t = re.sub(r"^[,.;:\s]+", "", t)
    return capitalize_sentences(t)


def capitalize_sentences(text: str) -> str:
    if not text:
        return text
    text = text[0].upper() + text[1:]
    return re.sub(r"([.?!…]\s+)([a-zàâäéèêëîïôöùûüç])", lambda m: m.group(1) + m.group(2).upper(), text)
