"""Guess an invoice's language (de, fr, it, en) from its text, by counting common invoice words."""

import re

WORDS = {
    "de": [
        "rechnung",
        "mwst",
        "betrag",
        "zahlbar",
        "fällig",
        "datum",
        "gesamt",
        "lieferung",
        "sehr geehrte",
        "bitte",
    ],
    "fr": [
        "facture",
        "tva",
        "montant",
        "payable",
        "échéance",
        "date",
        "total ttc",
        "livraison",
        "madame",
        "veuillez",
    ],
    "it": [
        "fattura",
        "iva",
        "importo",
        "pagabile",
        "scadenza",
        "data",
        "totale",
        "consegna",
        "gentili",
        "vogliate",
    ],
    "en": [
        "invoice",
        "vat",
        "amount",
        "payable",
        "due date",
        "date",
        "total",
        "delivery",
        "dear sir",
        "please",
    ],
}


def detect_lang(text: str) -> str:
    """Highest word count wins; 'unknown' when nothing matches (e.g. an empty reading)."""
    t = text.casefold()
    score = {
        lang: sum(len(re.findall(rf"\b{re.escape(w)}", t)) for w in words)
        for lang, words in WORDS.items()
    }
    best = max(score, key=score.get)
    return best if score[best] > 0 else "unknown"
