"""Plain-code reconciliation of the Apertus answer with OCR regex candidates and the QR bill.

The scored extraction must be what the invoice PRINTS, so this never corrects a value towards
the vendor master. It only (1) removes Elsinore's own data from the issuer, (2) fills a field
Apertus missed when exactly one printed candidate exists, and (3) fixes formatting.
Every change is logged in `notes` for the audit file.
"""

import re
import unicodedata

from invoice_triage.validate.checks import iban_is_valid, uid_is_valid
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
        if iban and 15 <= len(iban) <= 34 and iban not in seen and not iban.startswith("RF"):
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
    r"(?i)order|bestell|auftrag|commande|ordine|liefer|delivery|livraison|consegna|ddt|bolla"
)
_INVOICE_WORDS = re.compile(r"(?i)rechnung|invoice|facture|fattura|document|beleg|n°|nr|#")
_ORDER_NR = re.compile(
    r"(?i)(?:order|bestell|auftrag|liefer\w*|delivery|livraison)[\s\-]*(?:nr|n°|no|#)\.?"
)


def _number_printed(num: str, text: str) -> bool:
    """The invoice number appears with no digit glued to either side (OCR letters mapped)."""
    return any(_in_line(num, line) for line in text.splitlines())


def _in_line(num: str, line: str) -> bool:
    pat = r"(?<!\d)" + re.escape(_ocr_compact(num)) + r"(?!\d)"
    return re.search(pat, line.translate(_OCR_MAP)) is not None


def _only_order_number(num: str, text: str) -> bool:
    lines = [ln for ln in text.splitlines() if _in_line(num, ln)]
    return bool(lines) and all(
        _ORDER_WORDS.search(ln) and not _INVOICE_WORDS.search(_ORDER_NR.sub(" ", ln))
        for ln in lines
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


# One printed amount with two decimals: 58'199.10, 58.199,10, 58 199.10, 58199.10. OCR often glues
# neighbours ("58'199.104'714.13"); matching token by token still splits those correctly.
_AMOUNT_RE = re.compile(
    r"\d{1,3}(?:['’\u00a0 .]\d{3})+,\d{2}"  # 58.199,10 (decimal comma)
    r"|\d{1,3}(?:['’\u00a0 ,]\d{3})+\.\d{2}"  # 58'199.10, 58,199.10 (decimal point)
    r"|\d{1,3}(?:['’\u00a0 .,]\d{3})+[.,]\d{2}"  # 65.905.00 (OCR turned the comma into a dot)
    r"|\d+[.,]\d{2}"  # 58199.10
)


def _amount_token_printed(value: float, text: str) -> bool:
    """Whether the amount is printed as one number on the page.

    Stricter than _amount_printed, which searches all digits of the page joined together, so a
    misread like 58'799.10 can "match" across two neighbouring numbers ("...5879" + "910...").
    """
    cents = f"{value:.2f}".replace(".", "")
    return any(
        re.sub(r"\D", "", m.group()) == cents for m in _AMOUNT_RE.finditer(text.translate(_OCR_MAP))
    )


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


# --- Printed-spelling repairs (E8) -------------------------------------------------------------
_IBAN_SHAPE = re.compile(r"^[A-Z]{2}[0-9A-Z]{2}[A-Z0-9]{11,30}$")
_DIGIT_FOR = {"S": "5", "I": "1", "O": "0", "Z": "2", "B": "8", "L": "1", "G": "6"}


def iban_ocr_repair(iban: str) -> str | None:
    """A checksum-valid IBAN reachable by swapping OCR letter/digit look-alikes (S->5, I->1, O->0...).

    Returns it only when exactly one variant validates, so a genuinely wrong printed IBAN stays wrong.
    """
    pos = [i for i, c in enumerate(iban) if i >= 2 and c in _DIGIT_FOR]
    if not pos or len(pos) > 8:
        return None
    hits = set()
    for mask in range(1, 1 << len(pos)):
        chars = list(iban)
        for b, i in enumerate(pos):
            if mask >> b & 1:
                chars[i] = _DIGIT_FOR[chars[i]]
        cand = "".join(chars)
        if iban_is_valid(cand):
            hits.add(cand)
    return hits.pop() if len(hits) == 1 else None


def _strip(c: str) -> str:
    return "".join(x for x in unicodedata.normalize("NFKD", c) if x.isalnum()).lower()


def _typo_variants(sk: str) -> set[str]:
    """Spellings one data-typo away: a doubled letter or two neighbours swapped (not OCR confusions)."""
    out = {sk[: i + 1] + sk[i] + sk[i + 1 :] for i in range(len(sk)) if sk[i].isalpha()}
    out |= {
        sk[:i] + sk[i + 1] + sk[i] + sk[i + 2 :] for i in range(len(sk) - 1) if sk[i] != sk[i + 1]
    }
    out.discard(sk)
    return out


def printed_spelling(value: str | None, ocr: str) -> str | None:
    """Apply the printed typo when the literal OCR shows it at least twice and never shows the model's
    (corrected) spelling: 'Specialty' -> 'Speecialty', 'Urdorf' -> 'Urdofr' as printed.
    """
    if not value:
        return value
    sk = skeleton(value)
    flat = skeleton(ocr)
    if len(sk) < 4 or sk in flat:
        return value
    seen = [(flat.count(v), v) for v in _typo_variants(sk)]
    seen = [x for x in seen if x[0] >= 2]
    if len(seen) != 1:
        return value
    best = seen[0][1]
    idx = [i for i, c in enumerate(value) if _strip(c)]
    if len(idx) != len(sk):
        return value
    chars = list(value)
    # find first differing position
    k = next(i for i in range(len(sk)) if i >= len(best) or sk[i] != best[i])
    if len(best) == len(sk) + 1:  # doubled letter at k-1
        chars.insert(idx[k - 1] + 1, chars[idx[k - 1]])
    else:  # swap k and k+1
        a, b = idx[k], idx[k + 1]
        chars[a], chars[b] = chars[b], chars[a]
    return "".join(chars)


def _is_subsequence(short: str, long: str) -> bool:
    it = iter(long)
    return all(c in it for c in short)


def uid_cross_read(uid: str, ocr: str) -> str | None:
    """Two readers disagree on one UID digit: keep the single-digit variant of the model's UID that
    passes the check digit and agrees with the literal OCR digits (which may have dropped one)."""
    digits = re.sub(r"\D", "", uid)
    frags = [
        re.sub(r"\D", "", m.group(1))
        for m in re.finditer(r"CHE[\s\-–.:]*([\d.,'\s]{7,16})", ocr.translate(_OCR_MAP))
    ]
    frags = [f for f in frags if len(f) >= 7]
    if len(digits) != 9 or not frags:
        return None
    hits = set()
    for i in range(9):
        for d in "0123456789":
            v = digits[:i] + d + digits[i + 1 :]
            uid_v = f"CHE-{v[:3]}.{v[3:6]}.{v[6:]}"
            if (
                v != digits
                and uid_is_valid(uid_v)
                and any(_is_subsequence(f[:9], v) for f in frags)
            ):
                hits.add(uid_v)
    return hits.pop() if len(hits) == 1 else None


_MONTHS = {
    m: i + 1
    for names in (
        "januar februar märz april mai juni juli august september oktober november dezember",
        "janvier février mars avril mai juin juillet août septembre octobre novembre décembre",
        "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre",
        "january february march april may june july august september october november december",
    )
    for i, m in enumerate(names.split())
}
# abbreviations ("18 Jan 2026", "3 févr. 2025", "Sept. 4, 2025"); every 3-letter prefix maps to one month
_MONTHS |= {m[:3]: i for m, i in list(_MONTHS.items())}
_MONTHS |= {
    "sept": 9,
    "janv": 1,
    "févr": 2,
    "fevr": 2,
    "juil": 7,
    "set": 9,
    "mrz": 3,
    "fev": 2,
    "dez": 12,
}
_DATE_RE = re.compile(
    r"(?P<d>\d{1,2})[./](?P<m>\d{1,2})[./](?P<y>\d{4}|\d{2})\b"
    r"|(?P<Y>\d{4})-(?P<M>\d{2})-(?P<D>\d{2})"
    r"|(?P<dd>\d{1,2})\.?\s+(?P<mon>[A-Za-zäéûô]+)\s+(?P<yy>\d{4})"
    r"|(?P<dd3>\d{1,2})(?:\.|er|st|nd|rd|th)?\s+(?P<mon3>[A-Za-zäéèûô]+)\.?,?\s+(?P<yy3>\d{4})"
    r"|(?P<mon2>[A-Za-zäéèûô]+)\.?\s+(?P<dd2>\d{1,2})(?:st|nd|rd|th)?,\s+(?P<yy2>\d{4})"
)
_NOT_ISSUE = re.compile(
    r"liefer|delivery|dispatch|versand|order|bestell|auftrag|commande|livraison|consegna|ordine|"
    r"due|fällig|zahlbar|payable|échéance|scadenza|by \d|bis \d|leistung|period|zeitraum",
    re.IGNORECASE,
)
_ISSUE = re.compile(
    r"rechnungsdatum|belegdatum|invoice date|date of invoice|date de factur|data (della )?fattura|"
    r"^\s*[A-ZÄÖÜ][\w .'-]{1,30},\s*(den\s+|le\s+)?\d",
    re.IGNORECASE,
)


def _dates(line: str) -> list[str]:
    out = []
    for m in _DATE_RE.finditer(line):
        try:
            if m.group("d"):
                y = int(m.group("y"))
                y = y + 2000 if y < 100 else y
                d, mo = int(m.group("d")), int(m.group("m"))
            elif m.group("Y"):
                y, mo, d = int(m.group("Y")), int(m.group("M")), int(m.group("D"))
            elif m.group("mon3"):
                mo = _MONTHS.get(m.group("mon3").lower())
                if not mo:
                    continue
                y, d = int(m.group("yy3")), int(m.group("dd3"))
            elif m.group("mon2"):
                mo = _MONTHS.get(m.group("mon2").lower())
                if not mo:
                    continue
                y, d = int(m.group("yy2")), int(m.group("dd2"))
            else:
                mo = _MONTHS.get(m.group("mon").lower())
                if not mo:
                    continue
                y, d = int(m.group("yy")), int(m.group("dd"))
            if 1 <= mo <= 12 and 1 <= d <= 31:
                out.append(f"{y:04d}-{mo:02d}-{d:02d}")
        except ValueError:
            continue
    return out


def issue_date_fix(issued: str | None, text: str) -> str | None:
    """The model sometimes takes a delivery/order date. When its date is printed only on such lines
    and exactly one other date is printed as the issue date ('Basel, 02.10.2025', 'Belegdatum: ...'),
    use that one."""
    if not issued:
        return None
    lines = [ln for ln in text.splitlines() if _dates(ln)]
    on = [ln for ln in lines if issued in _dates(ln)]
    if not on or not all(_NOT_ISSUE.search(ln) for ln in on):
        return None
    issue = {
        d for ln in lines if _ISSUE.search(ln) and not _NOT_ISSUE.search(ln) for d in _dates(ln)
    }
    issue.discard(issued)
    return issue.pop() if len(issue) == 1 else None


def rf_is_valid(ref: str) -> bool:
    if not re.fullmatch(r"RF\d{2}[A-Z0-9]{1,21}", ref):
        return False
    r = ref[4:] + ref[:4]
    return int("".join(str(int(c, 36)) for c in r)) % 97 == 1


def complete_rf(ref: str, text: str) -> str | None:
    """An RF reference printed across lines ('RF71 0352 4150 ... 6555'): append the next digit groups
    until the ISO 11649 check passes."""
    flat = text.upper()
    m = re.search(r"\s*".join(map(re.escape, ref)), flat)
    if not m:
        return None
    tail = re.findall(r"(?<![\dA-Z])\d{1,8}(?![\dA-Z])", flat[m.end() : m.end() + 200])
    hits = set()
    for k in (1, 2, 3):
        cand = ref + "".join(tail[:k])
        if len(cand) <= 25 and rf_is_valid(cand):
            hits.add(cand)
    return hits.pop() if len(hits) == 1 else None


def accent_spelling(value: str | None, nv_text: str | None) -> str | None:
    """Restore accents the model dropped when the NVIDIA text prints the same letters with accents."""
    if not value or not nv_text or value in nv_text:
        return value
    sk = skeleton(value)
    for line in nv_text.splitlines():
        for m in re.finditer(r"[^\s·|,*]+(?:[ \-'.][^\s·|,*]+)*", line):
            cand = m.group(0).strip("*")
            if skeleton(cand) == sk and cand != value and any(ord(c) > 127 for c in cand):
                return cand
    return value


_NET_WORDS = re.compile(
    r"imponibil|netto|nettobetrag|exkl|excl|hors\s*tax|\bht\b|sub\s*-?total|zwischensumme|"
    r"base\s+imposable|taxable|steuerbar|aliquota|steuersatz|mwst-?satz|taux|"
    r"\d\s*\\?%",  # a VAT-table row ('0 %', Nemotron's LaTeX '0\\%') holds a base, not a total
    re.IGNORECASE,
)
_TOTAL_WORDS = re.compile(
    r"total|summe|gesamt|betrag|montant|importo|zu\s*zahlen|à\s*payer|a\s*payer|da\s*pagare|"
    r"amount\s*due|balance\s*due|zahlbar|payable",
    re.IGNORECASE,
)


def total_only_on_net_lines(total: float, texts: list[str]) -> bool:
    """True when an amount is printed in EVERY reading, and every line that holds it is a net /
    taxable-base line ('Imponibile 12'735.00', '0 % 12'735.00 0.00'). A total line, an amount-due
    line or a bare unlabelled amount ('17'376.-', label on the line above) means: cannot tell -> False."""
    from invoice_triage.eval.printed import (
        is_printed,  # whole-token match, not digits glued across a line
    )

    for text in texts:
        hits = [ln for ln in text.splitlines() if is_printed("total", total, ln)]
        if not hits:
            return False
        for line in hits:
            if not _NET_WORDS.search(line) or (
                _TOTAL_WORDS.search(line) and not _NET_WORDS.search(line)
            ):
                return False
    return True


def reconcile(
    ext: dict,
    prep: dict,
    known: dict[str, dict[str, str]] | None = None,
    registry: dict[str, str] | None = None,
) -> tuple[dict, list[str]]:
    ext = {
        **ext,
        "_alt": ext.get("_alt") or {},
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
    cands += [c for c in uid_candidates(prep.get("nv_text") or "") if c not in cands]
    if issuer.get("uid") and not STRICT_UID_RE.match(issuer["uid"]):
        fixed = norm_uid(issuer["uid"].upper().translate(_OCR_MAP).replace("CHE", "CHE"))
        if fixed and STRICT_UID_RE.match(fixed):
            notes.append(f"uid {issuer['uid']} read with OCR letters; fixed to {fixed}")
            issuer["uid"] = fixed
    if issuer.get("uid") and not STRICT_UID_RE.match(issuer["uid"]):
        notes.append(f"uid {issuer['uid']} is not a CHE number; dropped")
        issuer["uid"] = None
    if issuer.get("uid") and not uid_is_valid(issuer["uid"]):
        fixed = uid_cross_read(issuer["uid"], text)
        if fixed:
            notes.append(f"uid {issuer['uid']} fails its check digit; OCR digits give {fixed}")
            issuer["uid"] = fixed
    if not issuer.get("uid") and cands:
        issuer["uid"] = cands[0]
        notes.append(f"uid filled from OCR: {cands[0]}")

    # 3. IBAN: compact; prefer a checksum-valid printed candidate when Apertus' value is invalid.
    pay = ext["payment"]
    if pay.get("iban"):
        pay["iban"] = compact(pay["iban"]).upper()
        if (
            not _IBAN_SHAPE.match(pay["iban"])
            or not re.match(r"^[A-Z]{2}", pay["iban"])
            or pay["iban"].startswith("RF")
        ):
            notes.append(f"iban {pay['iban']} is not shaped like an IBAN (reference/BIC?); dropped")
            pay["iban"] = None
    if pay.get("iban") and not iban_is_valid(pay["iban"]):
        fixed = iban_ocr_repair(pay["iban"])
        if fixed:
            notes.append(f"iban {pay['iban']} read with OCR letters; fixed to {fixed}")
            pay["iban"] = fixed
    reg = (registry or {}).get(issuer.get("uid") or "")
    if pay.get("iban") and not iban_is_valid(pay["iban"]) and reg and iban_is_valid(reg):
        a, b = pay["iban"], compact(reg).upper()
        diff = [i for i in range(len(a)) if i >= len(b) or a[i] != b[i]]
        if len(a) == len(b) and 0 < len(diff) <= 4 and all(a[i] in _DIGIT_FOR for i in diff):
            notes.append(
                f"iban {a} differs from the registered one only by OCR look-alikes; {b} used"
            )
            pay["iban"] = b
    ibans = iban_candidates(text)
    if pay.get("iban") and not iban_is_valid(pay["iban"]):
        from rapidfuzz.distance import Levenshtein

        close = [c for c in ibans if iban_is_valid(c) and c[:4] == pay["iban"][:4]]
        if not close:  # the other reader printed a valid IBAN a character or two away
            nv_ibans = iban_candidates(prep.get("nv_text") or "")
            close = sorted(
                {
                    c
                    for c in ibans + nv_ibans
                    if iban_is_valid(c) and Levenshtein.distance(c, pay["iban"]) <= 2
                }
            )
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
        if pay["reference"].startswith("RF") and not rf_is_valid(pay["reference"]):
            full = complete_rf(pay["reference"], text) or complete_rf(
                pay["reference"], prep.get("nv_text") or ""
            )
            if full:
                notes.append(f"reference {pay['reference']} continues on the page; {full} used")
                pay["reference"] = full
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
        alts = [
            t
            for t in (ext.get("_alt") or {}).get("total", [])
            if isinstance(t, int | float) and _amount_printed(t, text)
        ]
        if alts:
            notes.append(
                f"total {tot} not found on the page; another reading's printed {alts[0]} used"
            )
            ext["total"] = alts[0]
        elif qr.get("amount") is not None and _amount_printed(qr["amount"], text):
            # The amount due on the QR bill is printed on the page: that is the invoice's total,
            # even when it leaves out the VAT (the model tends to add net + VAT itself).
            notes.append(f"total {tot} not found on the page; QR-bill amount {qr['amount']} used")
            ext["total"] = qr["amount"]
        else:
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

    # 5b. A net above the total is not the net: with credits or discounts the model copies a
    #     positive line (Swisscom: purchases 46.75, credits -43.75, total 26.75). No train
    #     invoice prints a net above its total. VAT lines with such a base go too.
    sub = ext.get("subtotal")
    tot = ext.get("total")
    if (
        isinstance(sub, int | float)
        and isinstance(tot, int | float)
        and tot >= 0
        and sub > tot + 0.005
    ):
        notes.append(
            f"subtotal {sub} is above the total {tot}, so it is a line, not the net; set to null"
        )
        ext["subtotal"] = None
    if isinstance(tot, int | float) and tot >= 0:
        kept = [x for x in lines if (_to_float(x[1]) or 0) <= tot + 0.005]
        if len(kept) != len(lines):
            notes.append("VAT lines with a base above the total dropped")
            lines = kept
    # 5c. No total printed: the model copied the net into `total`. The amount appears only on net /
    #     VAT-base lines in every reading, and no QR-bill amount confirms it -> total is not printed (R9).
    tot, sub = ext.get("total"), ext.get("subtotal")
    nv_all = prep.get("nv_text")
    if (
        tot is not None
        and sub is not None
        and abs(tot - sub) < 0.005
        and qr.get("amount") is None
        and total_only_on_net_lines(tot, [text] + ([nv_all] if nv_all else []))
    ):
        notes.append(f"total {tot} is printed only as the net / VAT base; no total printed")
        ext["total"] = None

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

    # A line carrying the VAT TOTAL instead of its own VAT (8.1 % of 1101.80 shown as 91.43 = 89.25 + 2.18):
    # when that amount equals sum(rate x base) over all lines, it is the VAT total, not a wrong line.
    def _rate(x):
        r = _to_float(x[0])
        return None if r is None else (r * 100 if r < 1 else r)

    if len(lines) > 1 and all(_rate(x) is not None and _to_float(x[1]) is not None for x in lines):
        computed = round(sum(_to_float(x[1]) * _rate(x) / 100 for x in lines), 2)
        for x in list(lines):
            amt = _to_float(x[2])
            if (
                amt is not None
                and abs(amt - computed) <= 0.02
                and abs(_to_float(x[1]) * _rate(x) / 100 - amt) > 0.05
            ):
                notes.append(
                    f"VAT total {amt} was put on the {_rate(x)} % line; used as the VAT total"
                )
                vat = vat if vat is not None else amt
                lines = [y for y in lines if y is not x]
    nv = prep.get("nv_text")

    def _both(v: float) -> bool:  # printed per the literal OCR and, when present, NVIDIA too
        return _amount_token_printed(v, text) and (not nv or _amount_token_printed(v, nv))

    checks["vat_amount"] = vat if vat is not None and _both(vat) else None
    checks["vat_lines"] = [
        x
        for x in lines
        if all(_to_float(v) is not None for v in x[1:])
        and _both(_to_float(x[1]))
        and _both(_to_float(x[2]))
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

    hn = (addr.get("house_number") or "").strip()
    st = addr.get("street") or ""
    if hn and st:
        new = re.sub(rf"^{re.escape(hn)}\s*,?\s+|\s*,?\s+{re.escape(hn)}$", "", st)
        if new and new != st:
            notes.append(f"street '{st}' -> '{new}' (house number is its own field)")
            addr["street"] = new

    both = text + "\n" + (prep.get("nv_text") or "")
    n_chf = len(re.findall(r"\bCHF\b|\bS?Fr\.", both))
    n_eur = len(re.findall(r"\bEUR\b|€", both))
    printed_cur = "CHF" if n_chf and not n_eur else "EUR" if n_eur and not n_chf else None
    if qr.get("currency") in ("CHF", "EUR"):
        printed_cur = qr["currency"]
    if printed_cur and ext.get("currency") != printed_cur:
        notes.append(f"currency {ext.get('currency')} -> {printed_cur} (the only currency printed)")
        ext["currency"] = printed_cur
    fixed = issue_date_fix(ext.get("issued_on"), both)
    if fixed:
        notes.append(
            f"issued_on {ext['issued_on']} is a delivery/order date; printed issue date {fixed} used"
        )
        ext["issued_on"] = fixed

    # 7b. Printed typos the model "corrected", and accents it dropped.
    nv = prep.get("nv_text")
    for target, key in ((issuer, "name"), (addr, "street"), (addr, "city")):
        new = accent_spelling(printed_spelling(target.get(key), text), nv)
        if new != target.get(key):
            notes.append(f"{key} '{target.get(key)}' -> '{new}' (as printed)")
            target[key] = new

    if issuer.get("name"):
        issuer["name"] = issuer["name"].replace("Sârl", "Sàrl").replace("S.à rl.", "S.à r.l.")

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
    ext.pop("_alt", None)
    return ext, notes
