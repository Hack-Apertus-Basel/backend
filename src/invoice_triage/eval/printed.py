"""Is an extracted value actually printed in the OCR text? (printed-or-null check)

The current reconcile step looks for an amount's digits anywhere in the page text, so a short
amount matches by accident. Here a number must appear as a whole token (not inside a longer
number), in a Swiss or plain rendering. Dates are tried in the usual printed formats.

A value that is not found is "not found in OCR text", which may also be an OCR miss, so the
report calls it the not-found rate and not a hallucination rate without that qualifier.
"""

import re
from datetime import date

FIELDS = (
    "number",
    "issued_on",
    "due_on",
    "subtotal",
    "total",
    "issuer.name",
    "issuer.uid",
    "payment.iban",
    "payment.reference",
)


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text).casefold()


def _has_token(haystack: str, needle: str) -> bool:
    """needle occurs in haystack and is not glued to another digit or letter on either side."""
    return re.search(rf"(?<![0-9A-Za-z]){re.escape(needle)}(?![0-9A-Za-z])", haystack) is not None


def _amount_renderings(value: float) -> list[str]:
    plain = f"{value:.2f}"
    whole, cents = plain.split(".")
    groups = f"{int(whole):,}"
    out = {plain, f"{whole},{cents}"}
    for sep in ("'", "’", " ", ",", ".", " "):
        out.add(groups.replace(",", sep) + "." + cents)
        out.add(groups.replace(",", sep) + "," + cents)
    if cents == "00":
        out |= {whole + ".-", whole + ".–", whole + ".—", whole}
        out |= {groups.replace(",", s) + ".-" for s in ("'", " ", ",", ".")}
    return sorted(out)


def _date_renderings(iso: str) -> list[str]:
    d = date.fromisoformat(iso)
    out = {
        d.isoformat(),
        f"{d.day:02d}.{d.month:02d}.{d.year}",
        f"{d.day}.{d.month}.{d.year}",
        f"{d.day:02d}.{d.month:02d}.{d.year % 100:02d}",
        f"{d.day:02d}/{d.month:02d}/{d.year}",
        f"{d.day}/{d.month}/{d.year}",
        f"{d.day:02d}-{d.month:02d}-{d.year}",
    }
    # month-name forms ("18 Jan 2026", "23. Juli 2025", "1 agosto 2024", "1er février 2025"), lower-case
    for names in _MONTHS:
        for m in {names[d.month - 1], names[d.month - 1][:3]}:
            for day in (str(d.day), f"{d.day:02d}"):
                for sep in (" ", ". ", "er "):
                    out.add(f"{day}{sep}{m} {d.year}")
                    out.add(f"{day}{sep}{m}. {d.year}")
                    out.add(f"{day}{sep}{m}, {d.year}")
            out.add(f"{m} {d.day}, {d.year}")
    return sorted(out)


_MONTHS = (
    [
        "january",
        "february",
        "march",
        "april",
        "may",
        "june",
        "july",
        "august",
        "september",
        "october",
        "november",
        "december",
    ],
    [
        "januar",
        "februar",
        "märz",
        "april",
        "mai",
        "juni",
        "juli",
        "august",
        "september",
        "oktober",
        "november",
        "dezember",
    ],
    [
        "janvier",
        "février",
        "mars",
        "avril",
        "mai",
        "juin",
        "juillet",
        "août",
        "septembre",
        "octobre",
        "novembre",
        "décembre",
    ],
    [
        "gennaio",
        "febbraio",
        "marzo",
        "aprile",
        "maggio",
        "giugno",
        "luglio",
        "agosto",
        "settembre",
        "ottobre",
        "novembre",
        "dicembre",
    ],
)


def is_printed(field: str, value, text: str) -> bool | None:
    """True/False if the value is (not) printed; None when the field is empty."""
    if value is None or value == "":
        return None
    if field in ("subtotal", "total"):
        return any(_has_token(text, r) for r in _amount_renderings(float(value)))
    if field in ("issued_on", "due_on"):
        low = re.sub(r"[ \t]+", " ", text.casefold())
        return any(_has_token(low, r) for r in _date_renderings(str(value)))
    if field in ("payment.iban", "payment.reference", "issuer.uid"):
        want = _squash(str(value))
        if field == "issuer.uid":
            want = want.removesuffix("mwst").removesuffix("tva").removesuffix("iva")
        return want in _squash(text)
    return _squash(str(value)) in _squash(text)


def _get(extraction: dict, path: str):
    node = extraction
    for part in path.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node


def not_found_report(extractions: dict[str, dict], texts: dict[str, str]) -> dict[str, dict]:
    """Per field: values filled, found in the OCR text, and the not-found rate."""
    report = {f: {"filled": 0, "found": 0, "not_found": 0, "ids_not_found": []} for f in FIELDS}
    for invoice_id, extraction in extractions.items():
        text = texts.get(invoice_id, "")
        for f in FIELDS:
            printed = is_printed(f, _get(extraction, f), text)
            if printed is None:
                continue
            row = report[f]
            row["filled"] += 1
            if printed:
                row["found"] += 1
            else:
                row["not_found"] += 1
                row["ids_not_found"].append(invoice_id)
    for row in report.values():
        row["not_found_rate"] = row["not_found"] / row["filled"] if row["filled"] else 0.0
    return report
