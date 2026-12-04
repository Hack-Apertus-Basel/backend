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


_ORDER_WORDS = re.compile(
    r"(?i)order|bestell|auftrag|commande|ordine|lieferschein|delivery|livraison|consegna|ddt|bolla"
)
_INVOICE_WORDS = re.compile(r"(?i)rechnung|invoice|facture|fattura|document|beleg|n°|nr|#")


def _number_printed(num: str, text: str) -> bool:
    """The invoice number appears with no digit glued to either side (OCR letters mapped)."""
    return any(_in_line(num, line) for line in text.splitlines())


def _in_line(num: str, line: str) -> bool:
    pat = r"(?<!\d)" + re.escape(_ocr_compact(num)) + r"(?!\d)"
    return re.search(pat, line.translate(_OCR_MAP)) is not None


def _only_order_number(num: str, text: str) -> bool:
    lines = [ln for ln in text.splitlines() if _in_line(num, ln)]
    return bool(lines) and all(
        _ORDER_WORDS.search(ln) and not _INVOICE_WORDS.search(ln) for ln in lines
    )


def _to_float(value) -> float | None:
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.replace("%", "").replace("'", "").strip())
        except ValueError:
            return None
    return None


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


_LEGAL = [
    (re.compile(r"\bS\.[aà]\.? ?r\.?l\.?(?=$|\s)"), "S.à r.l."),
    (re.compile(r"(?<=\w)\s*S[aà]rl\b"), " Sàrl"),
    (re.compile(r"\bSarl\b"), "Sàrl"),
]


def unglue(text: str | None) -> str | None:
    """Undo OCR that dropped spaces: 'BaselbietFoodServiceAG' -> 'Baselbiet Food Service AG'."""
    if not text:
        return text
    out = re.sub(r"\s*&\s*", " & ", text)
    out = re.sub(r"(?<=[a-zà-ÿ])(?=[A-ZÀ-Ý])", " ", out)
    out = out.replace("Gmb H", "GmbH").replace("e. K.", "e.K.")
    for pat, rep in _LEGAL:
        out = pat.sub(rep, out)
    return re.sub(r"\s{2,}", " ", out).strip()


def format_zip(zip_code: str | None, country: str | None) -> str | None:
    """Print postal codes the usual way per country (NL '8911 KH', IE 'V94 T9PX', GR '570 22')."""
    if not zip_code:
        return zip_code
    z = "".join(zip_code.split()).upper()
    if country == "NL" and re.fullmatch(r"\d{4}[A-Z]{2}", z):
        return f"{z[:4]} {z[4:]}"
    if country == "IE" and len(z) == 7:
        return f"{z[:3]} {z[3:]}"
    if country == "GR" and re.fullmatch(r"\d{5}", z):
        return f"{z[:3]} {z[3:]}"
    if country == "PT" and re.fullmatch(r"\d{7}", z):
        return f"{z[:4]}-{z[4:]}"
    return zip_code.strip()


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
    cands = uid_candidates(text.translate(_OCR_MAP))
    if issuer.get("uid") and not STRICT_UID_RE.match(issuer["uid"]):
        fixed = norm_uid(issuer["uid"].upper().translate(_OCR_MAP).replace("CHE", "CHE"))
        if fixed and STRICT_UID_RE.match(fixed):
            notes.append(f"uid {issuer['uid']} read with OCR letters; fixed to {fixed}")
            issuer["uid"] = fixed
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
    num = ext.get("number")
    qr_num = (qr.get("message") or "").split()[-1:] or [None]
    qr_num = qr_num[0]
    if num and not _number_printed(num, text):
        if qr_num and (qr_num in num or num in qr_num) and _number_printed(qr_num, text):
            notes.append(f"number {num} not on the page; QR-bill number {qr_num} used")
            ext["number"] = qr_num
        else:
            notes.append(f"number {num} not found on the page; set to null")
            ext["number"] = None
    elif num and _only_order_number(num, text):
        notes.append(f"number {num} is printed only as an order/delivery number; set to null")
        ext["number"] = None
    tot = ext.get("total")
    if (
        tot is not None
        and not _amount_printed(tot, text)
        and not (qr.get("amount") is not None and abs(qr["amount"] - tot) < 0.005)
    ):
        notes.append(f"total {tot} not found on the page; set to null")
        ext["total"] = None

    # 5. Net total: with several VAT rates the model sometimes copies one base instead of the net.
    checks = ext.get("_checks") if isinstance(ext.get("_checks"), dict) else {}
    checks = dict(checks)
    lines = [
        x for x in checks.get("vat_lines") or [] if isinstance(x, list | tuple) and len(x) == 3
    ]
    bases = [_to_float(x[1]) for x in lines]
    bases = [b for b in bases if b is not None]
    sub = ext.get("subtotal")
    if len(bases) > 1 and sub is not None and any(abs(sub - b) < 0.005 for b in bases):
        total_bases = round(sum(bases), 2)
        if _amount_printed(total_bases, text):
            notes.append(f"subtotal {sub} was one VAT base; printed net {total_bases} used")
            ext["subtotal"] = total_bases

    # 6. Keep for the arithmetic rule (R12) only VAT figures that are really printed, so a value
    #    the model computed or hallucinated cannot refuse an invoice.
    vat = _to_float(checks.get("vat_amount"))
    amounts = [_to_float(x[2]) for x in lines]
    if (
        len(lines) > 1
        and vat is not None
        and None not in amounts
        and any(abs(vat - a) < 0.005 for a in amounts)
    ):
        vat = round(sum(amounts), 2)  # the model copied one rate's VAT, not the VAT total
        if not _amount_printed(vat, text):
            vat = None
    checks["vat_amount"] = vat if vat is not None and _amount_printed(vat, text) else None
    checks["vat_lines"] = [
        x
        for x in lines
        if all(_to_float(v) is not None for v in x[1:])
        and _amount_printed(_to_float(x[1]), text)
        and _amount_printed(_to_float(x[2]), text)
    ]
    checks.pop("line_sum", None)
    ext["_checks"] = checks

    # 7. OCR glue and postal code format.
    addr = issuer["address"]
    for target, key in ((issuer, "name"), (addr, "street"), (addr, "city")):
        new = unglue(target.get(key))
        if new != target.get(key):
            notes.append(f"{key} '{target.get(key)}' -> '{new}' (spaces restored)")
            target[key] = new
    addr["zip"] = format_zip(addr.get("zip"), addr.get("country"))

    # 8. Spaces and accents lost by OCR: snap to a known spelling with identical letters.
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
