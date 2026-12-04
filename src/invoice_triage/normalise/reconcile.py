"""Plain-code reconciliation of the Apertus answer with OCR regex candidates and the QR bill.

The scored extraction must be what the invoice PRINTS, so this never corrects a value towards
the vendor master. It only (1) removes Elsinore's own data from the issuer, (2) fills a field
Apertus missed when exactly one printed candidate exists, and (3) fixes formatting.
Every change is logged in `notes` for the audit file.
"""

import re
import unicodedata

from invoice_triage.validate.checks import iban_is_valid
from invoice_triage.validate.rules import compact, norm_uid

ELSINORE_UID = "CHE-030.006.295"
UID_RE = re.compile(r"CHE[\s\-–.]*(\d{3})[\s.,']*(\d{3})[\s.,']*(\d{3})", re.IGNORECASE)
IBAN_RE = re.compile(r"\b([A-Z]{2}\d{2}(?:\s?[A-Z0-9]{2,4}){3,8})\b")


def ocr_text(prep: dict) -> str:
    text = "\n".join("\n".join(lines) for lines in prep["ocr_lines"])
    if prep.get("text_layer"):
        text += "\n" + prep["text_layer"]
    return text


def uid_candidates(text: str) -> list[str]:
    seen = []
    for m in UID_RE.finditer(text):
        uid = f"CHE-{m.group(1)}.{m.group(2)}.{m.group(3)}"
        if uid != ELSINORE_UID and uid not in seen:
            seen.append(uid)
    return seen


def iban_candidates(text: str) -> list[str]:
    seen = []
    for m in IBAN_RE.finditer(text.upper()):
        iban = compact(m.group(1))
        if iban and 15 <= len(iban) <= 34 and iban not in seen:
            seen.append(iban)
    return seen


REF_RE = re.compile(r"^(\d{27}|RF\d{2}[A-Z0-9]{1,21})$")
STRICT_UID_RE = re.compile(r"^CHE-\d{3}\.\d{3}\.\d{3}$")


def skeleton(text: str | None) -> str:
    """Letters and digits only, no accents, lower case: 'Mottier&BurnierSA' ~ 'Mottier & Burnier SA'."""
    if not text:
        return ""
    t = unicodedata.normalize("NFKD", text)
    return "".join(c for c in t if c.isalnum()).lower()


def snap(value: str | None, known: dict[str, str]) -> str | None:
    """Restore spaces/accents OCR lost, ONLY when the letters are identical to a known spelling.

    A misspelled name keeps its typo because its letters differ from every known spelling.
    """
    if not value:
        return value
    return known.get(skeleton(value), value)


_OCR_MAP = str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1", "S": "5", "B": "8"})


def _ocr_compact(text: str) -> str:
    """Text without spaces, with letters OCR confuses with digits mapped to digits."""
    return "".join(text.split()).translate(_OCR_MAP)


def _amount_printed(value: float, text: str) -> bool:
    """Whether an amount is printed in any usual format (digits only, so 1'234.50 = 1234,50)."""
    digits = re.sub(r"\D", "", _ocr_compact(text))
    cents = f"{value:.2f}".replace(".", "")
    whole = f"{value:.0f}" if abs(value - round(value)) < 0.005 else None
    if cents in digits:
        return True
    if whole is None:
        return False
    flat = re.sub(r"['’\s]", "", text)
    return re.search(re.escape(whole) + r"[.,]?[-—–]", flat) is not None


def reconcile(
    ext: dict, prep: dict, known: dict[str, dict[str, str]] | None = None
) -> tuple[dict, list[str]]:
    ext = {
        **ext,
        "issuer": {**ext["issuer"], "address": {**ext["issuer"]["address"]}},
        "payment": {**ext["payment"]},
    }
    notes = []
    text = ocr_text(prep)
    qr = prep.get("qr_bill") or {}
    issuer = ext["issuer"]

    # 1. Elsinore is never the issuer.
    if norm_uid(issuer.get("uid")) == ELSINORE_UID:
        issuer["uid"] = None
        notes.append("removed Elsinore's UID from issuer")
    if (issuer.get("name") or "").lower().startswith("elsinore"):
        cred = qr.get("creditor") or {}
        issuer["name"] = cred.get("name")
        for k in ("street", "house_number", "zip", "city", "country"):
            issuer["address"][k] = cred.get(k)
        notes.append(
            "issuer was Elsinore; replaced by the QR-bill creditor"
            if cred
            else "issuer was Elsinore; cleared"
        )

    # 2. UID: only a Swiss CHE number; otherwise take the printed candidate.
    if issuer.get("uid"):
        issuer["uid"] = norm_uid(issuer["uid"])
    cands = uid_candidates(text)
    if issuer.get("uid") and not STRICT_UID_RE.match(issuer["uid"]):
        notes.append(f"uid {issuer['uid']} is not a CHE number; dropped")
        issuer["uid"] = None
    if not issuer.get("uid") and cands:
        issuer["uid"] = cands[0]
        notes.append(f"uid filled from OCR: {cands[0]}")

    # 3. IBAN: compact; prefer a checksum-valid printed candidate when Apertus' value is invalid.
    pay = ext["payment"]
    if pay.get("iban"):
        pay["iban"] = compact(pay["iban"])
    ibans = iban_candidates(text)
    if pay.get("iban") and not iban_is_valid(pay["iban"]):
        close = [c for c in ibans if iban_is_valid(c) and c[:4] == pay["iban"][:4]]
        if len(close) == 1:
            notes.append(f"iban {pay['iban']} fails mod-97; printed candidate {close[0]} used")
            pay["iban"] = close[0]
    if not pay.get("iban"):
        valid = [c for c in ibans if iban_is_valid(c)]
        if len(set(valid)) == 1:
            pay["iban"] = valid[0]
            notes.append(f"iban filled from OCR: {valid[0]}")
    if pay.get("reference"):
        pay["reference"] = compact(pay["reference"])
        if not REF_RE.match(pay["reference"]):
            notes.append(f"reference {pay['reference']} is not a QR/RF reference; dropped")
            pay["reference"] = None
    if (
        not pay.get("reference")
        and qr.get("reference")
        and compact(qr["reference"]) in compact(text)
    ):
        pay["reference"] = compact(qr["reference"])
        notes.append("reference filled from the QR bill")
    if not pay.get("iban") and qr.get("iban"):
        pay["iban"] = compact(qr["iban"])
        notes.append("iban filled from the QR bill")

    # 4. Values must be printed: drop a number or total that appears nowhere on the pages.
    flat = _ocr_compact(text)
    num = ext.get("number")
    if num and _ocr_compact(num) not in flat:
        notes.append(f"number {num} not found on the page; set to null")
        ext["number"] = None
    tot = ext.get("total")
    if (
        tot is not None
        and not _amount_printed(tot, text)
        and not (qr.get("amount") is not None and abs(qr["amount"] - tot) < 0.005)
    ):
        notes.append(f"total {tot} not found on the page; set to null")
        ext["total"] = None

    # 5. Spaces and accents lost by OCR: snap to a known spelling with identical letters.
    known = dict(known or {})
    cred = qr.get("creditor") or {}
    for field, key in (("name", "name"), ("street", "street"), ("city", "city")):
        table = dict(known.get(field, {}))
        if cred.get(key):
            table[skeleton(cred[key])] = cred[key]
        target = issuer if field == "name" else issuer["address"]
        new = snap(target.get(key), table)
        if new != target.get(key):
            notes.append(f"{field} '{target.get(key)}' -> '{new}' (same letters)")
            target[key] = new
    return ext, notes
