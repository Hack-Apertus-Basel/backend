import io
import json
import re
from decimal import Decimal

import pypdf
import pytest
from export_test import audit
from lxml import etree
from PIL import Image

from invoice_triage.export import pdfa3
from invoice_triage.export.invoice import build as binv
from invoice_triage.export.pain001 import DEBTOR

NS = {"ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100"}


def source_pdf() -> bytes:
    out = io.BytesIO()
    Image.new("L", (300, 400), 255).save(out, "PDF")
    return out.getvalue()


def make(audit_attachment=True, **kw):
    return pdfa3.build(binv(audit(**kw)), source_pdf(), DEBTOR, audit_attachment=audit_attachment)


def test_attachments_and_metadata():
    r = pypdf.PdfReader(io.BytesIO(make()))
    root = r.trailer["/Root"]
    assert set(r.attachments) == {"factur-x.xml", "doc-1.audit.json"}
    rel = {a.get_object()["/F"]: a.get_object()["/AFRelationship"] for a in root["/AF"]}
    assert rel == {"factur-x.xml": "/Data", "doc-1.audit.json": "/Supplement"}
    assert root["/OutputIntents"][0].get_object()["/S"] == "/GTS_PDFA1"
    xmp = root["/Metadata"].get_object().get_data().decode()
    assert re.search(r"pdfaid:part>\s*3", xmp) and re.search(r"pdfaid:conformance>\s*B", xmp)
    assert json.loads(r.attachments["doc-1.audit.json"][0])["invoice_id"] == "doc-1"


def test_veraPDF_findings_stay_fixed():
    """veraPDF 1.28 flagged 6.1.3 (no trailer /ID) and 6.8 (MIME subtype double-escaped); both fixed."""
    pdf = make()
    r = pypdf.PdfReader(io.BytesIO(pdf))
    assert len(r.trailer["/ID"]) == 2
    assert b"#232F" not in pdf
    subtypes = {
        e.get_object()["/EF"]["/F"].get_object()["/Subtype"] for e in r.trailer["/Root"]["/AF"]
    }
    assert subtypes == {"/text/xml", "/application/json"}


def test_vat_bases_are_net_and_sum():
    xml = pypdf.PdfReader(io.BytesIO(make())).attachments["factur-x.xml"][0]
    t = etree.fromstring(xml)
    basis = [
        Decimal(x.text) for x in t.xpath("//ram:ApplicableTradeTax/ram:BasisAmount", namespaces=NS)
    ]
    head = Decimal(t.xpath("//ram:TaxBasisTotalAmount", namespaces=NS)[0].text)
    assert (
        sum(basis) == head == Decimal("100.00")
    )  # net, never gross (the donor builder wrote gross)


def test_refuses_when_not_derivable():
    with pytest.raises(ValueError, match="VAT band"):
        pdfa3.build(binv(audit(total=130.0)), source_pdf(), DEBTOR)


LINES = {
    "lines": [
        {
            "line_id": "1",
            "code": "A1",
            "description": "Widget",
            "quantity": 2.0,
            "unit": "Stk",
            "unit_code": "C62",
            "unit_price": 30.0,
            "vat_rate": 8.1,
            "net_amount": 60.0,
        },
        {
            "line_id": "2",
            "code": None,
            "description": "Work",
            "quantity": 1.0,
            "unit": "h",
            "unit_code": "HUR",
            "unit_price": 40.0,
            "vat_rate": 8.1,
            "net_amount": 40.0,
        },
    ],
    "check": {"ok": True, "problems": []},
}


def test_lines_make_en16931():
    pdf = pdfa3.build(binv(audit()), source_pdf(), DEBTOR, lines=LINES, audit_attachment=True)
    r = pypdf.PdfReader(io.BytesIO(pdf))
    t = etree.fromstring(r.attachments["factur-x.xml"][0])
    assert len(t.xpath("//ram:IncludedSupplyChainTradeLineItem", namespaces=NS)) == 2
    assert "EN 16931" in r.trailer["/Root"]["/Metadata"].get_object().get_data().decode()
    assert (
        json.loads(r.attachments["doc-1.audit.json"][0])["lines"]["lines"][1]["unit_code"] == "HUR"
    )


def test_unreconciled_lines_fall_back_to_basic_wl():
    bad = {**LINES, "check": {"ok": False, "problems": ["x"]}}
    r = pypdf.PdfReader(io.BytesIO(pdfa3.build(binv(audit()), source_pdf(), DEBTOR, lines=bad)))
    assert "BASIC WL" in r.trailer["/Root"]["/Metadata"].get_object().get_data().decode()


def test_vat_band_needs_vat_equal_to_net_times_rate():
    """KoSIT validator (Factur-X 1.09.2) rejected net 38234.40 / total 39653.04 as a 3.8 % band (BR-CO-17)."""
    from invoice_triage.export.bexio import vat_bands

    assert vat_bands(38234.40, 39653.04) == []
    assert vat_bands(1000.0, 1081.0)[0]["vat"] == 81.0


def test_default_is_one_attachment_only_for_french_factur_x():
    """Factur-X platforms expect factur-x.xml alone; the audit JSON is only added on request."""
    pdf = pdfa3.build(binv(audit()), source_pdf(), DEBTOR)
    r = pypdf.PdfReader(io.BytesIO(pdf))
    assert set(r.attachments) == {"factur-x.xml"}
    assert len(r.trailer["/Root"]["/AF"]) == 1
    assert r.trailer["/Root"]["/AF"][0].get_object()["/AFRelationship"] == "/Data"
    assert len(r.trailer["/ID"]) == 2
