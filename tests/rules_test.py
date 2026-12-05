"""Unit tests for Rulebook v1 (src/invoice_triage/validate/rules.py) on a tiny in-memory DB."""

import sqlite3

import pytest

from invoice_triage.validate.rules import (
    RULES,
    Records,
    check_iban_not_registered,
    check_printed_arithmetic,
    check_vat_rate_impossible,
    decide,
    norm_uid,
)

GOOD_UID = "CHE-014.506.955"  # valid mod-11
GOOD_IBAN = "CH6031768691892862795"  # valid mod-97


@pytest.fixture
def rec(tmp_path):
    path = tmp_path / "db.sqlite"
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE vendors (vendor_key INTEGER PRIMARY KEY, uid TEXT, name TEXT, iban TEXT,
          street TEXT, house_number TEXT, zip TEXT, city TEXT, country TEXT);
        CREATE TABLE blacklist (name TEXT, uid TEXT, iban TEXT, reason TEXT);
        CREATE TABLE paid_invoices (vendor_key INTEGER, invoice_number TEXT, issued_on TEXT,
          total REAL, currency TEXT, paid_on TEXT);
        """
    )
    con.execute(
        "INSERT INTO vendors VALUES (1, ?, 'Christen Management AG', ?, NULL, NULL, NULL,"
        " NULL, NULL)",
        (GOOD_UID, GOOD_IBAN),
    )
    con.execute(
        "INSERT INTO blacklist VALUES ('Perret Sàrl', 'CHE-002.847.786',"
        " 'CH3713357556958792899', 'fake_invoice_campaign')"
    )
    con.execute("INSERT INTO paid_invoices VALUES (1, '00001', '2024-07-13', 1.0, 'CHF', 'x')")
    con.commit()
    con.close()
    return Records.load(path)


def invoice(**over):
    ext = {
        "number": "00052",
        "currency": "CHF",
        "issuer": {"name": "Christen Mangement AG", "uid": GOOD_UID, "address": {}},
        "subtotal": 1838.00,
        "total": 1986.88,
        "payment": {"iban": GOOD_IBAN, "reference": None},
    }
    for key, value in over.items():
        if "." in key:
            a, b = key.split(".")
            ext[a] = {**ext[a], b: value}
        else:
            ext[key] = value
    return ext


def test_clean_invoice_with_name_typo_is_paid(rec):
    assert decide(invoice(), rec) == ("pay", [])


@pytest.mark.parametrize(
    ("change", "rule"),
    [
        ({"issuer.uid": None}, "R2_uid_missing"),
        ({"issuer.uid": "CHE-014.506.956"}, "R3_uid_checksum"),
        ({"issuer.uid": "CHE-002.847.786"}, "R1_blacklisted"),
        ({"issuer.name": "Perret Sàrl"}, "R1_blacklisted"),
        ({"number": "00001"}, "R5_already_paid"),
        ({"payment.iban": None}, "R6_iban_missing"),
        ({"payment.iban": "CH6031768691892862796"}, "R7_iban_checksum"),
        ({"total": None}, "R9_total_missing"),
        ({"number": None}, "R10_number_missing"),
        ({"total": 18226.29, "subtotal": 16461.50}, "R11_vat_rate_impossible"),
    ],
)
def test_each_rule_fires(rec, change, rule):
    disposition, reasons = decide(invoice(**change), rec)
    assert disposition == "not_pay"
    assert rule in reasons


def test_unknown_vendor(rec):
    _, reasons = decide(invoice(**{"issuer.uid": "CHE-130.686.112"}), rec)
    assert "R4_vendor_unknown" in reasons


def test_iban_not_registered_only_when_registry_has_one(rec):
    other = "CH5331639044375642167"
    assert check_iban_not_registered(invoice(**{"payment.iban": other}), rec)
    unknown_vendor = invoice(**{"issuer.uid": "CHE-130.686.112", "payment.iban": other})
    assert not check_iban_not_registered(unknown_vendor, rec)


def test_vat_rate_bounds(rec):
    assert not check_vat_rate_impossible(invoice(subtotal=100.0, total=108.10), rec)
    assert not check_vat_rate_impossible(invoice(subtotal=100.0, total=100.0), rec)
    assert check_vat_rate_impossible(invoice(subtotal=100.0, total=90.0), rec)
    assert check_vat_rate_impossible(invoice(subtotal=100.0, total=981.0), rec)


def test_printed_arithmetic(rec):
    ok = invoice(subtotal=1950.50, total=2108.49, _checks={"vat_amount": 157.99})
    bad_vat = invoice(subtotal=1950.50, total=2108.49, _checks={"vat_amount": 50.71})
    bad_line = invoice(_checks={"vat_lines": [[8.1, 4930.20, 128.19]]})
    bad_sum = invoice(subtotal=5267.65, _checks={"line_sum": 5366.65})
    assert not check_printed_arithmetic(ok, rec)
    assert check_printed_arithmetic(bad_vat, rec)
    assert check_printed_arithmetic(bad_line, rec)
    assert check_printed_arithmetic(bad_sum, rec)
    assert not check_printed_arithmetic(invoice(), rec)


def test_norm_uid_variants():
    assert norm_uid("CHE-014.506.955 MWST") == GOOD_UID
    assert norm_uid("che014506955") == GOOD_UID
    assert norm_uid(None) is None


def test_rule_ids_are_ordered_and_unique():
    ids = list(RULES)
    assert len(ids) == len(set(ids)) == 12


def test_printed_repairs():
    from invoice_triage.normalise.reconcile import (
        complete_rf,
        iban_ocr_repair,
        printed_spelling,
        rf_is_valid,
    )

    assert iban_ocr_repair("ITSSR3929177006455143840928") == "IT55R3929177006455143840928"
    assert printed_spelling("Urdorf", "8902 Urdofr ... Urdofr") == "Urdofr"
    # OCR confusions (ss -> b) are not data typos and are left alone.
    assert printed_spelling("Fabrikstraße", "Fabrikstrabe Fabrikstrabe") == "Fabrikstraße"
    assert printed_spelling("Urdorf", "Urdorf Urdofr Urdofr") == "Urdorf"
    full = complete_rf("RF7103524150", "Causale:RF7103524150 | Web www.x- 6555 | x.ch")
    assert full == "RF71035241506555" and rf_is_valid(full)


def test_uid_cross_read_and_net_mismatch():
    from invoice_triage.normalise.reconcile import uid_cross_read
    from invoice_triage.validate.rules import check_printed_arithmetic

    assert uid_cross_read("CHE-044.574.960", "CompanyUID:CHE-04.574.950MWST") == "CHE-044.574.950"
    ext = {
        "subtotal": 5267.65,
        "total": 5549.74,
        "_checks": {"vat_amount": None, "vat_lines": [[2.6, 4574.65, 118.94], [8.1, 792.0, 64.15]]},
    }
    assert check_printed_arithmetic(ext, None)


def test_issue_date_and_order_number():
    from invoice_triage.normalise.reconcile import _only_order_number, issue_date_fix

    text = "Basel, 02.10.2025\nOrder date 20.08.2025 · Delivery no. BL623168\nDue by 12.10.2025"
    assert issue_date_fix("2025-08-20", text) == "2025-10-02"
    assert issue_date_fix("2025-10-02", text) is None
    assert _only_order_number("66732-3", "Lieferung Nr. 66732-3")
    assert not _only_order_number("0021/2025", "Rechnung Nr. 0021/2025")


def test_unprinted_total_falls_back_to_the_printed_qr_amount():
    from invoice_triage.normalise.reconcile import reconcile

    ext = {
        "number": "00038",
        "issued_on": "2025-11-21",
        "due_on": "2025-12-21",
        "currency": "CHF",
        "issuer": {"name": "Pedrazzini Service Sagl", "address": {}, "uid": "CHE-005.891.743"},
        "subtotal": 30865.5,
        "total": 33365.61,  # net + VAT, computed by the model; not printed
        "payment": {"iban": None, "reference": None},
    }
    prep = {
        "ocr_lines": [
            [
                "Invoice 00038",
                "SUBTOTAL 30'865.50",
                "VAT AT 8.10% 2'500.11",
                "AMOUNT DUE CHF 30'865.50",
            ]
        ],
        "qr_bill": {"amount": 30865.5},
    }
    out, notes = reconcile(ext, prep)
    assert out["total"] == 30865.5
    assert any("QR-bill amount" in n for n in notes)


def test_net_above_the_total_is_a_line_not_the_net():
    from invoice_triage.normalise.reconcile import reconcile
    from invoice_triage.validate.rules import check_printed_arithmetic, check_vat_rate_impossible

    ext = {
        "number": "330031720612",
        "issued_on": "2026-12-03",
        "due_on": "2026-12-30",
        "currency": "CHF",
        "issuer": {"name": "Swisscom (Switzerland) Ltd", "address": {}, "uid": None},
        "subtotal": 46.75,  # the 'Purchases' line, before credits
        "total": 26.75,
        "payment": {"iban": None, "reference": None},
        "_checks": {"vat_amount": None, "vat_lines": [[0.0, 46.75, 0.0]]},
    }
    prep = {
        "ocr_lines": [
            [
                "Subscriptions 23.75",
                "Credits and discounts -43.75",
                "Purchases 46.75",
                "Invoice total incl. VAT in CHF 26.75",
            ]
        ],
        "qr_bill": {"amount": 26.75},
    }
    out, _notes = reconcile(ext, prep)
    assert out["subtotal"] is None and out["total"] == 26.75
    assert out["_checks"]["vat_lines"] == []
    assert not check_vat_rate_impossible(out, None)
    assert not check_printed_arithmetic(out, None)


def test_printed_dates_to_iso():
    from invoice_triage.normalise.reconcile import _dates

    cases = {
        "Sligo, 18 Jan 2026": "2026-01-18",  # EN short
        "PAY BY 20 February 2026": "2026-02-20",  # EN long
        "Due January 21, 2026": "2026-01-21",  # EN month first
        "Belegdatum: 23. Juli 2025": "2025-07-23",  # DE
        "Zahlbar bis 6. Aug. 2025": "2025-08-06",  # DE short
        "Basel, 3. März 2025": "2025-03-03",  # DE umlaut
        "Échéance 1er février 2025": "2025-02-01",  # FR 1er
        "Genève, le 3 févr. 2025": "2025-02-03",  # FR short
        "Payable le 15 août 2025": "2025-08-15",  # FR circumflex
        "Periodo: 1 agosto 2024": "2024-08-01",  # IT
        "Scadenza 30 ott 2024": "2024-10-30",  # IT short
        "Datum 14.02.2025": "2025-02-14",
        "Date 2025-02-14": "2025-02-14",
    }
    for text, iso in cases.items():
        assert _dates(text) == [iso], (text, _dates(text))
    assert _dates("Invoice 12 items 2025") == []


def test_total_printed_only_as_net():
    from invoice_triage.normalise.reconcile import total_only_on_net_lines

    no_total = "Dettaglio IVA   Imponibile   12735.00\nAliquota IVA   Imponibile   IVA\n0%   12735.00   0.00"
    assert total_only_on_net_lines(12735.0, [no_total]) is True
    with_total = no_total + "\nTotale fattura CHF 12'735.00"
    assert total_only_on_net_lines(12735.0, [with_total]) is False
    assert total_only_on_net_lines(12735.0, [no_total, "Betrag CHF 12 735.00"]) is False
    assert total_only_on_net_lines(500.0, [no_total]) is False  # not printed at all: not this case
    bare = "IVA al 8.1% su 17'376.-\n17'376.-"  # bare amount, label on another line: cannot tell
    assert total_only_on_net_lines(17376.0, [bare]) is False
    assert (
        total_only_on_net_lines(12735.0, [no_total, "nothing here"]) is False
    )  # one reader lacks it
    nv = "Dettaglio IVA & & Imponibile & 12 735.00\\\\\n & 0\\% & 12 735.00 & 0.00 & & \\\\"
    assert total_only_on_net_lines(12735.0, [no_total, nv]) is True  # Nemotron's LaTeX table
