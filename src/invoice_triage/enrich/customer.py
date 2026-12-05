"""Read the customer's (Elsinore's) VAT number from the invoice text, with plain code."""

from __future__ import annotations

import re

from invoice_triage.normalise.reconcile import ELSINORE_UID, UID_RE

# Words printed next to the customer's VAT number, e.g. "N°TVA client", "YOUR VAT NO.",
# "N.IVA CLIENTE", "Ihre MWST-Nr.", "Kunden-UID". OCR often drops the spaces.
CUSTOMER_LABEL = re.compile(
    r"client|cliente|kunde|customer|your|votre|vostr|ihre|destinat|acquirente|committente",
    re.IGNORECASE,
)
SUFFIX = re.compile(r"\s*(MWST|TVA|IVA|VAT)\b", re.IGNORECASE)


def _digits(uid: str | None) -> str:
    return re.sub(r"\D", "", uid or "")


def customer_vat(text: str, supplier_uid: str | None = None) -> dict:
    """The customer VAT number printed on the invoice.

    Returns {"value": "CHE-030.006.295 MWST" | None, "ours": bool | None}. A number counts when it is
    Elsinore's own, or when a customer label stands just before it and it is not the supplier's.
    "ours" is False when the invoice names another company as the customer.
    """
    ours, supplier = _digits(ELSINORE_UID), _digits(supplier_uid)
    unlabelled_ours = None
    for line in text.splitlines():
        for m in UID_RE.finditer(line):
            digits = "".join(m.groups())
            uid = f"CHE-{m.group(1)}.{m.group(2)}.{m.group(3)}"
            suffix = SUFFIX.match(line[m.end() :])
            value = f"{uid} {suffix.group(1).upper()}" if suffix else uid
            labelled = CUSTOMER_LABEL.search(line[max(0, m.start() - 40) : m.start()])
            if labelled and (digits == ours or digits != supplier):
                return {"value": value, "ours": digits == ours}
            if digits == ours:
                unlabelled_ours = value
    if unlabelled_ours:
        return {"value": unlabelled_ours, "ours": True}
    return {"value": None, "ours": None}
