"""Bexio purchase-bill DRAFT written to disk. Never posted: a human accepts it in Bexio.

Field names follow the brief from memory and are UNVERIFIED against docs.bexio.com; treat as a mapping
sketch. 'Booked in Bexio' must not be claimed. Paid state comes from Bexio's camt.053 bank import.
"""

from invoice_triage.export.invoice import clean_iban, clean_ref, decimal

SWISS_RATES = (0.0, 2.6, 3.8, 8.1)


def vat_bands(sub: float | None, tot: float | None, tol: float = 0.15) -> list[dict]:
    """One band from the implied rate, only when it sits on a Swiss rate; otherwise none (a human splits it)."""
    if not sub or tot is None or sub <= 0:
        return []
    rate = (tot - sub) / sub * 100
    near = min(SWISS_RATES, key=lambda r: abs(r - rate))
    vat = round(tot - sub, 2)
    if abs(near - rate) > tol or abs(round(sub * near / 100, 2) - vat) > 0.01:
        return []  # the printed VAT must equal net x rate to the cent (EN 16931 BR-CO-17), else a human splits it
    return [{"rate": near, "net": sub, "vat": vat, "gross": tot}]


def draft(inv: dict) -> dict:
    e = inv["extraction"]
    iss, adr, pay = (
        e.get("issuer") or {},
        (e.get("issuer") or {}).get("address") or {},
        e.get("payment") or {},
    )
    sub, tot = decimal(e.get("subtotal")), decimal(e.get("total"))
    bands = vat_bands(sub, tot)
    return {
        "status": "draft",
        "supplier": {
            "name": iss.get("name"),
            "uid": iss.get("uid"),
            "address": adr,
            "iban": clean_iban(pay.get("iban")),
            "find_or_create": True,
        },
        "vendor_invoice_number": e.get("number"),
        "bill_date": e.get("issued_on"),
        "due_date": e.get("due_on"),
        "currency": e.get("currency"),
        "vat_bands": bands,
        "net_total": sub,
        "gross_total": tot,
        "expense_account": None,  # chosen by a human; no default is guessed
        "payment_reference": clean_ref(pay.get("reference")),
        "attachment": inv["source_file"],
        "note": f"invoice_id={inv['invoice_id']}",  # blocks double posting
        "needs_human": ["expense_account"] + ([] if bands else ["vat_split"]),
    }
