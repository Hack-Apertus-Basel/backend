from invoice_triage.validate import (
    iban_is_valid,
    parse_swiss_amount,
    qr_reference_is_valid,
    totals_are_consistent,
    uid_is_valid,
)


def test_iban_valid_and_invalid():
    assert iban_is_valid("CH93 0076 2011 6238 5295 7")
    assert not iban_is_valid("CH93 0076 2011 6238 5295 8")
    assert not iban_is_valid("CH93 0076 2011 6238 5295")  # wrong length
    assert not iban_is_valid(None)


def test_uid_check_digit():
    assert uid_is_valid("CHE-109.322.551")
    assert uid_is_valid("CHE-109.322.551 MWST")
    assert not uid_is_valid("CHE-109.322.552")
    assert not uid_is_valid("")
    assert not uid_is_valid(None)


def test_qr_reference():
    assert qr_reference_is_valid("21 00000 00003 13947 14300 09017")
    assert not qr_reference_is_valid("21 00000 00003 13947 14300 09018")
    assert not qr_reference_is_valid("12345")


def test_swiss_amounts():
    assert parse_swiss_amount("23'086.26") == 23086.26
    assert parse_swiss_amount("1'775.-") == 1775.0
    assert parse_swiss_amount("CHF 12.-") == 12.0
    assert parse_swiss_amount("1.234,50") == 1234.5
    assert parse_swiss_amount("12,5") == 12.5
    assert parse_swiss_amount("abc") is None
    assert parse_swiss_amount(None) is None


def test_totals():
    assert totals_are_consistent(22855.0, 231.26, 23086.26) is True
    assert totals_are_consistent(22855.0, 231.26, 23100.0) is False
    assert totals_are_consistent(None, 231.26, 23086.26) is None
