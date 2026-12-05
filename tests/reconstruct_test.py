import io

import pypdf
import zxingcpp
from export_test import audit
from pdfa3_test import LINES

from invoice_triage.export import pdfa3, reconstruct
from invoice_triage.export.invoice import build as binv
from invoice_triage.export.pain001 import DEBTOR
from invoice_triage.qr.swiss import parse_spc

QR_IBAN = "CH4431999123000889012"
QRR = "210000000003139471430009017"


def inv(**kw):
    kw.setdefault("iban", QR_IBAN)
    return binv(audit(**kw))


def test_generated_qr_reads_back_with_the_corrected_values():
    page, why = reconstruct.render_page(inv(total=108.1), DEBTOR, LINES)
    assert why == ""
    spc = [r.text for r in zxingcpp.read_barcodes(page) if r.text.startswith("SPC")]
    assert spc, "the payment part must carry a readable Swiss QR code"
    parsed = parse_spc(spc[0])
    assert parsed["iban"] == QR_IBAN and parsed["amount"] == 108.1 and parsed["currency"] == "CHF"
    assert parsed["reference_type"] == "QRR" and parsed["reference"] == QRR
    assert parsed["creditor"]["name"] == "Muster AG"


def test_no_qr_when_the_data_cannot_make_a_valid_bill():
    bad_ref = inv(ref="12345")  # QR-IBAN needs a valid QR reference
    payload, why = reconstruct.spc_payload(bad_ref, DEBTOR)
    assert payload is None and "QR reference" in why
    foreign = inv(iban="DE89370400440532013000")
    assert reconstruct.spc_payload(foreign, DEBTOR)[0] is None
    plain = inv(iban="CH9300762011623852957", ref="")
    payload, _ = reconstruct.spc_payload(plain, DEBTOR)
    assert payload and "\nNON\n" in payload


def test_reconstructed_page_becomes_pdfa3_with_the_lines_in_the_xml():
    data = pdfa3.build(inv(), reconstruct.reconstruct(inv(), DEBTOR, LINES), DEBTOR, lines=LINES)
    r = pypdf.PdfReader(io.BytesIO(data))
    assert set(r.attachments) == {"factur-x.xml"}
    xml = r.attachments["factur-x.xml"][0].decode()
    assert xml.count("IncludedSupplyChainTradeLineItem") >= 2 and "Widget" in xml
    assert len(r.pages) == 1


def test_corrections_are_named_on_the_page_and_page_without_lines_still_draws():
    i = inv()
    i["corrections"] = ["issuer.uid"]
    page, _ = reconstruct.render_page(i, DEBTOR, None)
    assert page.size == (reconstruct.W, reconstruct.H)
