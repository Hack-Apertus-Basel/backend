import csv
import json

import pytest
from openpyxl import load_workbook

from invoice_triage.export import bexio, ledger, pain001
from invoice_triage.export.invoice import PaymentBlocked, approve_payment, build

QR = "CH4431999123000889012"  # SIX example QR-IBAN
ADDR = {
    "street": "Bahnhofstrasse",
    "house_number": "1",
    "zip": "8001",
    "city": "Zürich",
    "country": "CH",
}


def audit(
    i="doc-1",
    disp="pay",
    flags=(),
    iban="CH9300762011623852957",
    ref="210000000003139471430009017",
    total=108.1,
):
    return {
        "id": i,
        "disposition": disp,
        "flags": list(flags),
        "reason": "x",
        "qr_bill": None,
        "models": [{"name": "apertus-70b", "role": "extraction", "prompt": "a1-v5"}],
        "extraction": {
            "number": "N1",
            "issued_on": "2026-01-02",
            "due_on": "2026-02-01",
            "currency": "CHF",
            "subtotal": 100.0,
            "total": total,
            "issuer": {"name": "Muster AG", "uid": "CHE-100.000.000", "address": ADDR},
            "payment": {"iban": iban, "reference": ref},
        },
    }


def test_ledger_formats(tmp_path):
    inv = build(audit(iban="CH93 0076 2011 6238 5295 7"))
    ledger.write_csv([inv], tmp_path / "l.csv")
    rows = list(csv.DictReader((tmp_path / "l.csv").open(encoding="utf-8")))
    assert list(rows[0]) == ledger.COLUMNS
    r = rows[0]
    assert r["iban"] == "CH9300762011623852957" and r["vat_total"] == "8.1" and r["reviewer"] == ""
    assert "null" not in (tmp_path / "l.csv").read_text(encoding="utf-8").lower()
    ledger.write_xlsx([inv], tmp_path / "l.xlsx")
    ws = load_workbook(tmp_path / "l.xlsx").active
    assert (
        ws.freeze_panes == "A2" and ws["J2"].value == 108.1 and ws["J2"].number_format == "#,##0.00"
    )


def test_gate_blocks_hard_flags():
    for code in ("vendor_blacklisted", "already_paid", "prompt_injection"):
        inv = build(audit(disp="not_pay", flags=[{"code": code, "rule": "R", "severity": "block"}]))
        with pytest.raises(PaymentBlocked):
            approve_payment(inv, "alaa")
    with pytest.raises(PaymentBlocked):
        approve_payment(build(audit()), "")
    assert approve_payment(build(audit()), "alaa")["payment"]["status"] == "approved"


def test_pain001_batch_sums_and_skips():
    ok = approve_payment(build(audit("a", iban=QR)), "alaa")
    ok2 = approve_payment(build(audit("b", total=50.0)), "alaa")
    bad = approve_payment(build(audit("c", iban="CH0000000000000000000")), "alaa")
    xml, skipped = pain001.build([ok, ok2, bad], "2026-12-05", "M1")
    assert skipped == [("c", ["creditor IBAN invalid"])]
    assert pain001.check_totals(xml) == []
    s = xml.decode()
    assert (
        "<CtrlSum>158.10</CtrlSum>" in s
        and "<Prtry>QRR</Prtry>" in s
        and "<EndToEndId>a</EndToEndId>" in s
    )
    # QR reference with a normal IBAN falls back to free text (QRR needs a QR-IBAN)
    assert s.count("<Ustrd>") == 1


def test_unapproved_never_in_batch():
    _, skipped = pain001.build([build(audit())], "2026-12-05", "M1")
    assert skipped[0][1] == ["not approved by a human"]


def test_bexio_draft_only():
    d = bexio.draft(build(audit(total=108.1)))
    assert (
        d["status"] == "draft"
        and d["vat_bands"][0]["rate"] == 8.1
        and d["note"] == "invoice_id=doc-1"
    )
    assert "expense_account" in d["needs_human"]
    assert (
        bexio.draft(build(audit(total=130.0)))["vat_bands"] == []
    )  # 30% implied: a human splits it


def test_reference_checks():
    assert pain001.mod10_ok("210000000003139471430009017") and pain001.iban_valid(QR)
    assert pain001.rf_ok("RF18539007547034") and not pain001.rf_ok("RF19539007547034")
    json.dumps(build(audit()))
