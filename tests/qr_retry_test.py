"""Swiss QR bill retry ladder on synthetic pages (no real invoice data)."""

import numpy as np
import pytest
from PIL import Image, ImageFilter

from invoice_triage.qr.swiss import decode_qr_bill, decode_qr_bill_with_attempt, parse_spc

zxingcpp = pytest.importorskip("zxingcpp")

_SPC_LINES = (
    "SPC",
    "0200",
    "1",
    "CH4431999123000889012",
    "S",
    "Muster Test AG",
    "Teststrasse",
    "1",
    "8000",
    "Zuerich",
    "CH",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "1949.75",
    "CHF",
    "S",
    "Kunde Test AG",
    "Weg",
    "2",
    "4000",
    "Basel",
    "CH",
    "QRR",
    "210000000003139471430009017",
    "Rechnung 42",
    "EPD",
)
SPC = "\n".join(_SPC_LINES)
A4_200DPI = (1654, 2339)


def _page(qr_px: int = 362) -> Image.Image:
    """A blank A4 page at 200 DPI with a QR bill code in the payment part (46 mm = 362 px)."""
    code = zxingcpp.create_barcode(SPC, zxingcpp.BarcodeFormat.QRCode, ec_level="M")
    qr = Image.fromarray(
        np.asarray(zxingcpp.write_barcode_to_image(code, scale=1, add_quiet_zones=False))
    )
    qr = qr.convert("RGB").resize((qr_px, qr_px), Image.NEAREST)
    page = Image.new("RGB", A4_200DPI, "white")
    page.paste(qr, (520, 1820))
    return page


def _blurred(page: Image.Image) -> Image.Image:
    """A blurry low-resolution scan: downscaled to ~45 DPI, upscaled back, then blurred."""
    w, h = page.size
    small = page.resize((int(w * 0.22), int(h * 0.22)), Image.BILINEAR)
    return small.resize((w, h), Image.BILINEAR).filter(ImageFilter.GaussianBlur(2.6))


def test_parse_spc_reads_the_synthetic_payload():
    parsed = parse_spc(SPC)
    assert parsed["iban"] == "CH4431999123000889012"
    assert parsed["amount"] == 1949.75
    assert parsed["reference"] == "210000000003139471430009017"


def test_clean_page_decodes_on_the_first_pass():
    parsed, attempt = decode_qr_bill_with_attempt([_page()])
    assert parsed["iban"] == "CH4431999123000889012"
    assert attempt == "page-200dpi"


def test_degraded_page_fails_plain_decode_but_retry_recovers_it():
    page = _blurred(_page())
    plain = [r for r in zxingcpp.read_barcodes(page) if r.text.startswith("SPC")]
    assert not plain  # the old single 200 DPI attempt finds nothing
    parsed, attempt = decode_qr_bill_with_attempt([page])
    assert parsed is not None and parsed["reference"] == "210000000003139471430009017"
    assert attempt != "page-200dpi" and attempt.startswith(("crop-", "page-"))


def test_rotated_degraded_page_is_recovered():
    page = _blurred(_page()).rotate(90, expand=True)
    parsed, attempt = decode_qr_bill_with_attempt([page])
    assert parsed is not None and parsed["amount"] == 1949.75
    assert attempt is not None


def test_qr_bill_on_the_second_page_names_that_page():
    parsed, attempt = decode_qr_bill_with_attempt(
        [Image.new("RGB", A4_200DPI, "white"), _blurred(_page())]
    )
    assert parsed is not None
    assert "-p2-" in attempt


def test_page_without_qr_bill_gives_none_and_no_attempt():
    blank = Image.new("RGB", A4_200DPI, "white")
    assert decode_qr_bill_with_attempt([blank]) == (None, None)
    assert decode_qr_bill([blank]) is None
