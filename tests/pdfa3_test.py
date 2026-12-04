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


def make(**kw):
    return pdfa3.build(binv(audit(**kw)), source_pdf(), DEBTOR)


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
