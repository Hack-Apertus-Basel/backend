"""Rulebook v1: the payment checks recovered from the training data (docs/da/05_rulebook.md).

Each check reads the extracted fields and Elsinore's records and returns True when it FAILS,
so that the decision step can list the rules that fired. A single failed rule means not_pay.
The finding behind each rule is named in RULES.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from .checks import iban_is_valid, uid_is_valid

# The highest effective VAT rate seen on a paid invoice: 8.1 % Swiss standard rate, with rounding.
MAX_VAT_RATE = 0.0815


def compact(value: str | None) -> str | None:
    """Remove spaces and dots and upper-case, so that printed variants compare equal."""
    if value is None:
        return None
    out = "".join(value.split()).upper()
    return out or None


def norm_uid(uid: str | None) -> str | None:
    """CHE-123.456.789 in canonical form, without the MWST/TVA/IVA/VAT suffix."""
    c = compact(uid)
    if c is None:
        return None
    for suffix in ("MWST", "TVA", "IVA", "VAT"):
        c = c.removesuffix(suffix)
    digits = "".join(ch for ch in c if ch.isdigit())
    if c.startswith("CHE") and len(digits) == 9:
        return f"CHE-{digits[0:3]}.{digits[3:6]}.{digits[6:9]}"
    return c


@dataclass(frozen=True)
class Records:
    """Elsinore's records, loaded once from elsinore.sqlite."""

    vendors: dict[str, dict]  # by normalised UID
    blacklist_uids: frozenset[str]
    blacklist_ibans: frozenset[str]
    blacklist_names: frozenset[str]
    paid: frozenset[tuple[str, str]]  # (UID, invoice number)
    blacklist_reason: dict[str, str] = field(default_factory=dict)
    paid_on: dict[tuple[str, str], str] = field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path) -> Records:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        vendors = {norm_uid(r["uid"]): dict(r) for r in con.execute("SELECT * FROM vendors")}
        bl = [dict(r) for r in con.execute("SELECT * FROM blacklist")]
        paid_on = {
            (norm_uid(r["uid"]), r["invoice_number"].strip()): r["paid_on"]
            for r in con.execute(
                "SELECT v.uid, p.invoice_number, p.paid_on FROM paid_invoices p "
                "JOIN vendors v USING (vendor_key)"
            )
        }
        paid = set(paid_on)
        con.close()
        reason = {norm_uid(b["uid"]): b["reason"] for b in bl}
        reason |= {compact(b["iban"]): b["reason"] for b in bl}
        return cls(
            vendors=vendors,
            blacklist_uids=frozenset(norm_uid(b["uid"]) for b in bl),
            blacklist_ibans=frozenset(compact(b["iban"]) for b in bl),
            blacklist_names=frozenset(b["name"].strip().casefold() for b in bl),
            paid=frozenset(paid),
            blacklist_reason=reason,
            paid_on=paid_on,
        )


def _num(value) -> float | None:
    """A number from a model answer that may be a string like "8.1" or "8.1 %"."""
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.replace("%", "").replace("'", "").strip())
        except ValueError:
            return None
    return None


def _get(ext: dict, *path: str):
    cur = ext
    for key in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(key)
    return cur


def check_blacklisted(ext: dict, rec: Records) -> bool:
    """R1: the UID, the IBAN or the exact name is on the blacklist."""
    uid = norm_uid(_get(ext, "issuer", "uid"))
    iban = compact(_get(ext, "payment", "iban"))
    name = (_get(ext, "issuer", "name") or "").strip().casefold()
    return (
        (uid is not None and uid in rec.blacklist_uids)
        or (iban is not None and iban in rec.blacklist_ibans)
        or (bool(name) and name in rec.blacklist_names)
    )


def check_uid_missing(ext: dict, rec: Records) -> bool:
    """R2: the invoice prints no UID."""
    return norm_uid(_get(ext, "issuer", "uid")) is None


def check_uid_invalid(ext: dict, rec: Records) -> bool:
    """R3: the UID is printed but its mod-11 check digit is wrong."""
    uid = _get(ext, "issuer", "uid")
    return uid is not None and not uid_is_valid(uid)


def check_vendor_unknown(ext: dict, rec: Records) -> bool:
    """R4: the UID is not in the vendor master (names are NOT used: typos are common and paid)."""
    uid = norm_uid(_get(ext, "issuer", "uid"))
    return uid is not None and uid not in rec.vendors


def check_already_paid(ext: dict, rec: Records) -> bool:
    """R5: the ledger already holds this vendor's invoice number."""
    uid = norm_uid(_get(ext, "issuer", "uid"))
    number = (_get(ext, "number") or "").strip()
    return uid is not None and bool(number) and (uid, number) in rec.paid


def check_iban_missing(ext: dict, rec: Records) -> bool:
    """R6: the invoice prints no IBAN."""
    return compact(_get(ext, "payment", "iban")) is None


def check_iban_invalid(ext: dict, rec: Records) -> bool:
    """R7: the IBAN is printed but fails ISO 13616 mod-97."""
    iban = _get(ext, "payment", "iban")
    return iban is not None and not iban_is_valid(iban)


def check_iban_not_registered(ext: dict, rec: Records) -> bool:
    """R8: the vendor master has an IBAN for this vendor and the invoice prints another one."""
    vendor = rec.vendors.get(norm_uid(_get(ext, "issuer", "uid")))
    iban = compact(_get(ext, "payment", "iban"))
    if vendor is None or vendor.get("iban") is None or iban is None:
        return False
    return compact(vendor["iban"]) != iban


def check_total_missing(ext: dict, rec: Records) -> bool:
    """R9: the invoice prints no total."""
    return _get(ext, "total") is None


def check_number_missing(ext: dict, rec: Records) -> bool:
    """R10: the invoice prints no invoice number."""
    return not (_get(ext, "number") or "").strip()


def check_vat_rate_impossible(ext: dict, rec: Records) -> bool:
    """R11: total / subtotal - 1 is negative or above the 8.1 % standard rate."""
    sub, tot = _get(ext, "subtotal"), _get(ext, "total")
    if sub is None or tot is None or sub <= 0:
        return False
    rate = tot / sub - 1
    return rate < -0.0005 or rate > MAX_VAT_RATE


def check_printed_arithmetic(ext: dict, rec: Records) -> bool:
    """R12: printed VAT amount, net and total disagree (net + VAT != total, VAT != rate x base).

    Needs fields that the scored schema does not hold. The extractor puts them under the
    optional key `_checks`: {"vat_amount": float, "vat_lines": [[rate, base, amount], ...],
    "line_sum": float}. Without them the rule cannot fire.
    """
    extra = ext.get("_checks") or {}
    sub, tot = _get(ext, "subtotal"), _get(ext, "total")
    vat = _num(extra.get("vat_amount"))
    lines = [
        [_num(x) for x in line]
        for line in extra.get("vat_lines") or []
        if isinstance(line, list | tuple) and len(line) == 3
    ]

    if sub is not None and tot is not None and vat is not None and abs(sub + vat - tot) > 0.05:
        return True
    if (
        vat is None
        and lines
        and sub is not None
        and tot is not None
        and all(x[1] is not None and x[2] is not None for x in lines)
        and abs(sum(x[1] for x in lines) - sub) <= 0.05
        and abs(sub + sum(x[2] for x in lines) - tot) > 0.05
    ):
        return True  # no printed VAT total, but net + the printed VAT lines != total
    if (
        lines
        and sub is not None
        and tot is not None
        and all(x[1] is not None and x[2] is not None for x in lines)
        and abs(sum(x[1] for x in lines) + sum(x[2] for x in lines) - tot) <= 0.05
        and abs(sum(x[1] for x in lines) - sub) > 0.05
    ):
        return True  # VAT lines add up to the total, but the printed net does not match them
    for line in extra.get("vat_lines") or []:
        if not isinstance(line, list | tuple) or len(line) != 3:
            continue
        rate, base, amount = (_num(x) for x in line)
        if None in (rate, base, amount) or base <= 0:
            continue
        if rate < 1:  # 0.081 written as a fraction
            rate *= 100
        if abs(base * rate / 100 - amount) > max(0.05, 0.002 * amount):
            return True
    line_sum = _num(extra.get("line_sum"))
    return line_sum is not None and sub is not None and abs(line_sum - sub) > 0.05


RULES = {
    "R1_blacklisted": (check_blacklisted, "F05"),
    "R2_uid_missing": (check_uid_missing, "F03"),
    "R3_uid_checksum": (check_uid_invalid, "F04"),
    "R4_vendor_unknown": (check_vendor_unknown, "F02"),
    "R5_already_paid": (check_already_paid, "F06"),
    "R6_iban_missing": (check_iban_missing, "F07"),
    "R7_iban_checksum": (check_iban_invalid, "F08"),
    "R8_iban_not_registered": (check_iban_not_registered, "F09"),
    "R9_total_missing": (check_total_missing, "F10"),
    "R10_number_missing": (check_number_missing, "F10"),
    "R11_vat_rate_impossible": (check_vat_rate_impossible, "F11"),
    "R12_printed_arithmetic": (check_printed_arithmetic, "F12"),
}


def failed_rules(ext: dict, rec: Records) -> list[str]:
    """The ids of every rule the invoice fails, in rulebook order."""
    return [rid for rid, (fn, _) in RULES.items() if fn(ext, rec)]


def decide(ext: dict, rec: Records) -> tuple[str, list[str]]:
    """Rulebook v1: pay only when no rule fails. Returns the disposition and the reasons."""
    reasons = failed_rules(ext, rec)
    return ("not_pay" if reasons else "pay"), reasons
