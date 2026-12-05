from invoice_triage.eval.printed import is_printed, not_found_report


def test_amount_must_be_a_whole_token():
    assert is_printed("total", 1234.5, "Total CHF 1'234.50") is True
    assert is_printed("total", 1234.5, "Total CHF 1234.50") is True
    assert is_printed("total", 1234.5, "Total 1.234,50 EUR") is True
    # the old digit-anywhere check would accept these
    assert is_printed("total", 34.5, "Total CHF 1'234.50") is False
    assert is_printed("total", 4.5, "Rechnung 14.50") is False


def test_round_amounts_with_dash_notation():
    assert is_printed("total", 1775.0, "Total Fr. 1'775.-") is True
    assert is_printed("total", 1775.0, "Total 1775.00") is True


def test_dates_in_printed_formats():
    assert is_printed("issued_on", "2024-07-19", "Datum 19.07.2024") is True
    assert is_printed("issued_on", "2024-07-19", "Date 19/07/2024") is True
    assert is_printed("due_on", "2024-08-18", "Datum 19.07.2024") is False


def test_iban_reference_and_uid_ignore_spaces_and_suffix():
    text = "IBAN CH14 3159 0351 5426 8944 5 Ref 55 63 89 UID CHE-313.358.926 MWST"
    assert is_printed("payment.iban", "CH1431590351542689445", text) is True
    assert is_printed("payment.reference", "556389", text) is True
    assert is_printed("issuer.uid", "CHE-313.358.926 TVA", text) is True
    assert is_printed("issuer.uid", "CHE-313.358.927", text) is False


def test_empty_value_is_not_checked_and_name_is_case_insensitive():
    assert is_printed("total", None, "x") is None
    assert is_printed("issuer.name", "Bugnon Sàrl", "BUGNON  SÀRL Martigny") is True


def test_report_counts_and_ids():
    ex = {
        "a": {"total": 10.0, "payment": {"iban": "CH93 0076 2011 6238 5295 7"}},
        "b": {"total": 99.0, "payment": {"iban": None}},
    }
    tx = {"a": "Total 10.00 IBAN CH9300762011623852957", "b": "Total 12.00"}
    r = not_found_report(ex, tx)
    assert r["total"]["filled"] == 2 and r["total"]["not_found"] == 1
    assert r["total"]["ids_not_found"] == ["b"]
    assert r["total"]["not_found_rate"] == 0.5
    assert r["payment.iban"]["filled"] == 1 and r["payment.iban"]["not_found"] == 0


def test_month_name_dates():
    assert is_printed("issued_on", "2026-01-18", "Sligo, 18 Jan 2026") is True
    assert is_printed("issued_on", "2025-07-23", "Belegdatum: 23. Juli 2025") is True
    assert is_printed("due_on", "2024-10-30", "Scadenza 30 ottobre 2024") is True
    assert is_printed("due_on", "2025-02-01", "Échéance 1er février 2025") is True
    assert is_printed("due_on", "2026-02-20", "PAY BY 20 February 2026") is True
    assert is_printed("due_on", "2026-02-20", "PAY BY 21 February 2026") is False
    assert is_printed("due_on", "2026-02-02", "12 February 2026") is False
