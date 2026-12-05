"""Turn failed rules into flags a clerk can act on: what is wrong, the evidence, how to fix it.

Texts are fixed per rule so the same problem always reads the same way (auditable).
Codes match the frontend's check titles (frontend docs/api-contract.md).
"""

from invoice_triage.validate.rules import Records, compact, norm_uid

FLAGS = {
    "R1_blacklisted": (
        "vendor_blacklisted",
        "R1",
        "The vendor is on Elsinore's blacklist ({detail}).",
        "Do not pay. Forward the invoice to compliance.",
    ),
    "R2_uid_missing": (
        "uid_missing",
        "R2",
        "The invoice shows no company UID, so the vendor cannot be identified.",
        "Ask the vendor for a corrected invoice that shows its UID (CHE-xxx.xxx.xxx).",
    ),
    "R3_uid_checksum": (
        "uid_checksum_invalid",
        "R3",
        "The UID {uid} has a wrong check digit: it is not a real company number.",
        "Ask the vendor for a corrected invoice; check the UID in the commercial register.",
    ),
    "R4_vendor_unknown": (
        "vendor_uid_unknown",
        "R4",
        "The UID {uid} is not in the vendor master: Elsinore does not buy from this company.",
        "If the purchase is genuine, onboard the vendor (contract, UID, IBAN) and run the invoice again.",
    ),
    "R5_already_paid": (
        "already_paid",
        "R5",
        "Invoice {number} from this vendor was already paid on {paid_on}.",
        "Do not pay twice. Reply to the vendor with the payment date.",
    ),
    "R6_iban_missing": (
        "iban_missing",
        "R6",
        "The invoice shows no IBAN to pay to.",
        "Ask the vendor for a corrected invoice with its bank details.",
    ),
    "R7_iban_checksum": (
        "iban_checksum_invalid",
        "R7",
        "The IBAN {iban} fails its check digits: it cannot be a valid account.",
        "Ask the vendor for a corrected invoice.",
    ),
    "R8_iban_not_registered": (
        "iban_vendor_mismatch",
        "R8",
        "The IBAN {iban} is not the one on file for this vendor ({registered_iban}).",
        "Confirm the bank change by phone with a known contact before paying or updating the record.",
    ),
    "R9_total_missing": (
        "total_missing",
        "R9",
        "No total amount could be read: none is printed, or the value read is not on the page.",
        "Check the amount due on the page; if there is none, ask the vendor for a complete invoice.",
    ),
    "R10_number_missing": (
        "number_missing",
        "R10",
        "The invoice shows no invoice number.",
        "Ask the vendor for a complete invoice with a number.",
    ),
    "R11_vat_rate_impossible": (
        "vat_rate_invalid",
        "R11",
        "Net {subtotal} and total {total} imply a VAT rate of {rate}, outside 0-8.1 %.",
        "Ask the vendor for a credit note and a corrected invoice.",
    ),
    "R12_printed_arithmetic": (
        "vat_sum_mismatch",
        "R12",
        "The printed VAT, net and total do not add up ({detail}).",
        "Ask the vendor for a credit note and a corrected invoice.",
    ),
}


def _details(rule: str, ext: dict, rec: Records) -> dict:
    issuer, pay = ext.get("issuer") or {}, ext.get("payment") or {}
    uid = norm_uid(issuer.get("uid"))
    vendor = rec.vendors.get(uid) or {}
    sub, tot = ext.get("subtotal"), ext.get("total")
    d = {
        "uid": issuer.get("uid"),
        "iban": pay.get("iban"),
        "number": ext.get("number"),
        "registered_iban": vendor.get("iban"),
        "subtotal": sub,
        "total": tot,
        "rate": f"{(tot / sub - 1):.1%}" if sub and tot else "?",
        "paid_on": "an earlier date",
        "detail": "",
    }
    if rule == "R1_blacklisted":
        d["detail"] = (
            rec.blacklist_reason.get(uid)
            or rec.blacklist_reason.get(compact(pay.get("iban")))
            or "listed"
        )
    if rule == "R5_already_paid":
        d["paid_on"] = rec.paid_on.get((uid, (ext.get("number") or "").strip()), "an earlier date")
    if rule == "R12_printed_arithmetic":
        c = ext.get("_checks") or {}
        d["detail"] = (
            f"net {sub}, VAT {c.get('vat_amount')}, total {tot}, VAT lines {c.get('vat_lines')}"
        )
    return d


def explain(rules: list[str], ext: dict, rec: Records) -> list[dict]:
    flags = []
    for rule in rules:
        code, rid, why, fix = FLAGS[rule]
        details = _details(rule, ext, rec)
        flags.append(
            {
                "code": code,
                "rule": rid,
                "severity": "block",
                "message": why.format(**details),
                "fix": fix,
                "evidence": {
                    k: v for k, v in details.items() if v not in (None, "", "?") and k in why
                },
            }
        )
    return flags
