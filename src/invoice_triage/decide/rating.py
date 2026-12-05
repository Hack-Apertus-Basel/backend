"""Invoice triage rating and rule-based auto-pay confidence."""

from invoice_triage.validate.rules import RULES

MISMATCH_FLAGS = frozenset({
    "already_paid",
    "iban_checksum_invalid",
    "iban_vendor_mismatch",
    "reference_checksum_invalid",
    "total_mismatch",
    "uid_checksum_invalid",
    "vat_rate_invalid",
    "vat_sum_mismatch",
    "vendor_blacklisted",
})


def invoice_rating(audit: dict) -> int | None:
    """Return 1 for a mismatch, 2 for review, or 3 for a payment recommendation."""
    disposition = audit.get("disposition")
    if disposition == "pay":
        return 3
    if disposition != "not_pay":
        return None
    if any(flag.get("code") in MISMATCH_FLAGS for flag in audit.get("flags") or []):
        return 1
    return 2


def auto_pay_confidence(audit: dict) -> dict[str, int] | None:
    """Score the automatic recommendation with a hold gate and a review cap."""
    rating = invoice_rating(audit)
    if rating is None:
        return None
    total = len(RULES)
    flagged = {
        flag.get("rule") or flag.get("code")
        for flag in audit.get("flags") or []
        if flag.get("rule") or flag.get("code")
    }
    clear = max(0, total - len(flagged))
    cap = {1: 0, 2: 50, 3: 100}[rating]
    score = (cap * clear + total // 2) // total
    return {"score": score, "total_rules": total, "rules_without_flags": clear}
