"""One invoice.json per invoice. Ledger, pain.001 and Bexio payloads are all generated from it."""

import re
from datetime import UTC, datetime

# a human click on "pay" is refused when any of these fired (spec: blacklist, already paid, injection)
HARD_BLOCKS = {"vendor_blacklisted", "already_paid", "prompt_injection"}
PAYMENT_STATUSES = ("not_sent", "approved", "sent", "executed", "rejected")


def clean_iban(v) -> str:
    return re.sub(r"\s+", "", str(v or "")).upper()


def clean_ref(v) -> str:
    return re.sub(r"\s+", "", str(v or ""))


def decimal(v) -> float | None:
    """Plain decimal from a number or a Swiss-formatted string (1'234.50, 1 234,50)."""
    if v is None or v == "":
        return None
    if isinstance(v, int | float):
        return round(float(v), 2)
    s = re.sub(r"[\s'’]", "", str(v))
    if "," in s and "." not in s:
        s = s.replace(",", ".")
    try:
        return round(float(s), 2)
    except ValueError:
        return None


def evidence(ext: dict, qr: dict | None) -> dict:
    """Where each key field came from: the QR bill (decoded, exact) or the OCR + Apertus reading."""
    pay = ext.get("payment") or {}
    qr = qr or {}
    src = {}
    src["iban"] = (
        "qr_bill"
        if qr.get("iban") and clean_iban(qr["iban"]) == clean_iban(pay.get("iban"))
        else "ocr+apertus"
    )
    src["reference"] = (
        "qr_bill"
        if qr.get("reference") and clean_ref(qr["reference"]) == clean_ref(pay.get("reference"))
        else "ocr+apertus"
    )
    src["total"] = (
        "qr_bill"
        if qr.get("amount") is not None and decimal(qr["amount"]) == decimal(ext.get("total"))
        else "ocr+apertus"
    )
    for k in ("number", "issued_on", "due_on", "currency", "subtotal", "issuer"):
        src[k] = "ocr+apertus"
    return src


def build(audit: dict, review: dict | None = None, source_file: str | None = None) -> dict:
    """Merge a pipeline audit record and an optional human review into invoice.json."""
    review = review or {}
    ext = audit.get("extraction") or {}
    flags = audit.get("flags") or []
    codes = [f["code"] for f in flags]
    needs_human = audit.get("disposition") != "pay" or any(
        f.get("severity") == "review" for f in flags
    )
    return {
        "invoice_id": audit["id"],
        "source_file": source_file or f"{audit['id']}.pdf",
        "processed_at": audit.get("processed_at")
        or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "extraction": ext,
        "evidence": evidence(ext, audit.get("qr_bill")),
        "decision": audit.get("disposition", "not_pay"),
        "reason": audit.get("reason", ""),
        "reason_codes": codes,
        "flags": flags,
        "needs_human": needs_human,
        "review": {
            "reviewer": review.get("reviewer"),
            "action": review.get("action"),
            "reviewed_at": review.get("reviewed_at"),
        },
        "payment": {
            "status": review.get("payment_status", "not_sent"),
            "end_to_end_id": audit["id"],
            "bank_status": None,
            "execution_date": review.get("execution_date"),
        },
        "models": audit.get("models") or [],
    }


class PaymentBlocked(Exception):
    pass


def approve_payment(inv: dict, reviewer: str, now: str | None = None) -> dict:
    """The human 'pay' click. Refused unless the pipeline said pay and no hard block fired."""
    codes = set(inv["reason_codes"])
    hard = sorted(codes & HARD_BLOCKS)
    if hard:
        raise PaymentBlocked(f"blocked: {', '.join(hard)}")
    if inv["decision"] != "pay":
        raise PaymentBlocked("blocked: decision is not_pay")
    if not reviewer:
        raise PaymentBlocked("blocked: a named reviewer is required")
    inv = {
        **inv,
        "review": {
            **inv["review"],
            "reviewer": reviewer,
            "action": "approve_pay",
            "reviewed_at": now or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        "payment": {**inv["payment"], "status": "approved"},
    }
    return inv
