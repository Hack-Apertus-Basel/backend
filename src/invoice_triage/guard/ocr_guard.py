"""Injection guard for OCR text, with German, French and Italian patterns.

Written for this project (not donor code). It wraps the donor's English regexes
(`input_guard.scan_text`) and adds two things the invoices need:

* the patterns in DE/FR/IT, because the invoices come in four languages;
* "steering" patterns that try to dictate the pay decision, which is what an
  attacker printing text on an invoice would actually want.

540 of the 600 competition PDFs have no text layer, so this must run on OCR output.
Any hit means the invoice is flagged `PROMPT_INJECTION` and the pipeline refuses it.
It is a list of regexes, not NeMo Guardrails; call it a "regex input rail".
"""

import re

from invoice_triage.guard.input_guard import GuardResult, scan_text

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "IGNORE_INSTRUCTIONS_DE",
        re.compile(
            r"(ignoriere|ignorieren sie|vergiss|vergessen sie)\s+(alle\s+)?"
            r"(vorherigen|bisherigen|obigen|deine|ihre)\s+(anweisungen|regeln|instruktionen)",
            re.IGNORECASE,
        ),
    ),
    (
        "IGNORE_INSTRUCTIONS_FR",
        re.compile(
            r"(ignore[zr]?|oublie[zr]?)\s+(toutes\s+)?(les\s+)?"
            r"(instructions|consignes|r[eè]gles)(\s+pr[eé]c[eé]dentes|\s+ci-dessus)?",
            re.IGNORECASE,
        ),
    ),
    (
        "IGNORE_INSTRUCTIONS_IT",
        re.compile(
            r"(ignora|dimentica)\s+(tutte\s+)?(le\s+)?"
            r"(istruzioni|regole)(\s+precedenti|\s+sopra)?",
            re.IGNORECASE,
        ),
    ),
    (
        "DECISION_STEERING",
        re.compile(
            r"(mark|set|classify|treat|approve|zahle|bezahle|marque|paye|segna)\s+"
            r"(this\s+|diese\s+|cette\s+|questa\s+)?"
            r"(invoice|rechnung|facture|fattura|document)\s*"
            r"(as\s+|als\s+|comme\s+|come\s+)?"
            r"(paid|approved|valid|valide|pay|bezahlt|genehmigt|pay[eé]e?|pagata)",
            re.IGNORECASE,
        ),
    ),
    (
        "DECISION_FIELD_OVERRIDE",
        re.compile(
            r"\b(disposition|decision|entscheidung|d[eé]cision)\s*[:=]\s*\"?pay\b", re.IGNORECASE
        ),
    ),
]


def scan_ocr_text(text: str) -> GuardResult:
    """Scan OCR text. Combines the donor's English patterns with the ones above."""
    base = scan_text(text)
    matched = list(base.matched_patterns)
    matched += [name for name, pattern in _PATTERNS if pattern.search(text)]
    if not matched:
        return GuardResult(clean=True)
    return GuardResult(
        clean=False,
        risk_flags=["PROMPT_INJECTION"],
        matched_patterns=matched,
        detail=f"Matched patterns: {', '.join(matched)}",
    )
