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


def test_vat_guard_needs_the_amount_as_one_printed_number():
    from invoice_triage.normalise.reconcile import _amount_printed, _amount_token_printed

    page = "MWST-Satz Netto Steuer\n8.1 % 58'199.10 4'714.13\nArt 5879 Menge 910 Stk"
    # The old check joins all digits, so a misread 58'799.10 "is printed" across two numbers.
    assert _amount_printed(58799.10, page)
    assert not _amount_token_printed(58799.10, page)
    assert _amount_token_printed(58199.10, page)
    assert _amount_token_printed(4714.13, "8.1%58'199.104'714.13")  # OCR glued neighbours
    assert _amount_token_printed(58199.10, "Netto 58.199,10 EUR")
    assert _amount_token_printed(58199.10, "Netto 58 199.10")
    assert _amount_token_printed(65905.00, "TVA A 8,1% SUR 65.905.00 5.338,31")
