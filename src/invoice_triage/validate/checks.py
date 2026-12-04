"""Checksum and arithmetic checks that need no model.

Each function is pure and returns a plain value so that the decision stage can turn it
into a named flag with evidence.
"""

import re

_UID_RE = re.compile(r"^CHE-?(\d{3})\.?(\d{3})\.?(\d{3})$", re.IGNORECASE)
_UID_SUFFIX_RE = re.compile(r"\s*(MWST|TVA|IVA|VAT)\s*$", re.IGNORECASE)
_IBAN_LENGTHS = {"CH": 21, "LI": 21}
_UID_WEIGHTS = (5, 4, 3, 2, 7, 6, 5, 4)
_MOD10_TABLE = (0, 9, 4, 6, 8, 2, 7, 1, 3, 5)


def iban_is_valid(iban: str | None) -> bool:
    """True when the IBAN has a plausible shape and passes ISO 13616 mod-97."""
    if not iban:
        return False
    compact = "".join(iban.split()).upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", compact):
        return False
    expected_length = _IBAN_LENGTHS.get(compact[:2])
    if expected_length is not None and len(compact) != expected_length:
        return False
    rearranged = compact[4:] + compact[:4]
    digits = "".join(str(int(char, 36)) for char in rearranged)
    return int(digits) % 97 == 1


def uid_is_valid(uid: str | None) -> bool:
    """True when a Swiss UID (CHE-123.456.789, optional MWST/TVA/IVA/VAT) has a correct check digit."""
    if not uid:
        return False
    cleaned = _UID_SUFFIX_RE.sub("", " ".join(uid.split()))
    match = _UID_RE.match(cleaned)
    if not match:
        return False
    digits = [int(char) for char in "".join(match.groups())]
    total = sum(weight * digit for weight, digit in zip(_UID_WEIGHTS, digits[:8], strict=True))
    check = 11 - (total % 11)
    if check == 11:
        check = 0
    return check != 10 and check == digits[8]


def qr_reference_is_valid(reference: str | None) -> bool:
    """True when a 27-digit Swiss QR reference has a correct modulo-10 recursive check digit."""
    if not reference:
        return False
    compact = "".join(reference.split())
    if not re.fullmatch(r"\d{27}", compact):
        return False
    carry = 0
    for char in compact[:-1]:
        carry = _MOD10_TABLE[(carry + int(char)) % 10]
    return (10 - carry) % 10 == int(compact[-1])


def parse_swiss_amount(text: str | None) -> float | None:
    """Read an amount as printed on Swiss invoices: 23'086.26, 1'775.-, 1 775,50, CHF 12.-."""
    if text is None:
        return None
    cleaned = re.sub(r"(?i)\b(chf|eur|fr\.?|sfr\.?)\b|[€]", "", text).strip()
    cleaned = cleaned.replace("’", "'").replace(" ", " ")
    cleaned = re.sub(r"[.,]-+$|\.—$|,—$", ".00", cleaned)
    cleaned = re.sub(r"['\s]", "", cleaned)
    if re.fullmatch(r"-?\d+,\d{1,2}", cleaned):
        cleaned = cleaned.replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+,\d{1,2}", cleaned):
        cleaned = cleaned.replace(".", "").replace(",", ".")
    if not re.fullmatch(r"-?\d+(\.\d+)?", cleaned):
        return None
    return float(cleaned)


def totals_are_consistent(
    subtotal: float | None, vat: float | None, total: float | None, tolerance: float = 0.05
) -> bool | None:
    """Whether subtotal + VAT equals the total, within a rounding tolerance.

    Returns None when a figure is missing, because then the check cannot be made.
    """
    if subtotal is None or vat is None or total is None:
        return None
    return abs(subtotal + vat - total) <= tolerance
