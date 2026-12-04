"""PDF/A-3b archive file per invoice: original invoice + Factur-X XML + our audit JSON.

Uses drafthorse (Apache-2.0, XSD-validated serialisation) for the XML and PDF attachment. The XML is
the Factur-X BASIC WL profile because we extract totals and VAT, not invoice lines. Reference reading
only: the GPL-3 E-Rechnung REST API (mapping ideas), horstoeko/zugferd (PHP, not used).

Archive format, not a bank instruction. Do not claim conformance without running a validator
(`verapdf --flavour 3b` for the PDF, the Factur-X schematron for the XML).
"""

import io
import json
from decimal import Decimal

import pypdf
from drafthorse.models.accounting import ApplicableTradeTax
from drafthorse.models.document import Document
from drafthorse.models.party import TaxRegistration
from drafthorse.models.payment import PaymentMeans, PaymentTerms
from drafthorse.pdf import attach_xml
from PIL import ImageCms
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
    create_string_object,
)

from invoice_triage.export.bexio import vat_bands
from invoice_triage.export.invoice import clean_iban, decimal

PROFILE = "BASIC WL"
GUIDELINE = "urn:factur-x.eu:1p0:basicwl"
D = lambda v: Decimal(str(v)).quantize(Decimal("0.01"))


def problems(inv: dict) -> list[str]:
    e = inv["extraction"]
    iss = e.get("issuer") or {}
    out = []
    if not e.get("number"):
        out.append("invoice number missing")
    if not e.get("issued_on"):
        out.append("issue date missing")
    if not iss.get("name") or not (iss.get("address") or {}).get("country"):
        out.append("seller name or country missing")
    if e.get("currency") not in ("CHF", "EUR"):
        out.append("currency missing")
    if not vat_bands(decimal(e.get("subtotal")), decimal(e.get("total"))):
        out.append("VAT band not derivable (needs a human)")
    return out


def to_xml(inv: dict, buyer: dict) -> bytes:
    """Factur-X BASIC WL from invoice.json. Per-rate base is NET (the donor builder wrote gross: wrong)."""
    from datetime import date

    e = inv["extraction"]
    iss, adr, pay = e["issuer"], e["issuer"].get("address") or {}, e.get("payment") or {}
    sub, tot = decimal(e["subtotal"]), decimal(e["total"])
    band = vat_bands(sub, tot)[0]
    doc = Document()
    doc.context.guideline_parameter.id = GUIDELINE
    doc.header.id = e["number"]
    doc.header.type_code = "380"
    doc.header.issue_date_time = date.fromisoformat(e["issued_on"])
    ag = doc.trade.agreement
    ag.seller.name = iss["name"]
    ag.seller.address.line_one = " ".join(
        x for x in (adr.get("street"), adr.get("house_number")) if x
    )
    ag.seller.address.postcode = adr.get("zip") or ""
    ag.seller.address.city_name = adr.get("city") or ""
    ag.seller.address.country_id = adr["country"]
    if iss.get("uid"):
        ag.seller.tax_registrations.add(
            TaxRegistration(id=("VA", iss["uid"].replace(" ", "") + " MWST"))
        )
    ag.buyer.name = buyer["name"]
    ag.buyer.address.line_one = f"{buyer['street']} {buyer['house_number']}"
    ag.buyer.address.postcode = buyer["zip"]
    ag.buyer.address.city_name = buyer["city"]
    ag.buyer.address.country_id = buyer["country"]
    st = doc.trade.settlement
    st.currency_code = e["currency"]
    pm = PaymentMeans(
        type_code="58"
    )  # SEPA/credit transfer; 30 is the generic credit transfer code
    pm.type_code = "30"
    if pay.get("iban"):
        pm.payee_account.iban = clean_iban(pay["iban"])
    st.payment_means.add(pm)
    if pay.get("reference"):
        st.payment_reference = "".join(str(pay["reference"]).split())
    if e.get("due_on"):
        t = PaymentTerms()
        t.due = date.fromisoformat(e["due_on"])
        st.terms.add(t)
    tax = ApplicableTradeTax()
    tax.calculated_amount = D(band["vat"])
    tax.basis_amount = D(band["net"])  # net, so the bands sum to TaxBasisTotalAmount
    tax.type_code = "VAT"
    tax.category_code = "S" if band["rate"] > 0 else "Z"
    tax.rate_applicable_percent = D(band["rate"])
    st.trade_tax.add(tax)
    ms = st.monetary_summation
    ms.line_total = D(sub)
    ms.charge_total = D(0)
    ms.allowance_total = D(0)
    ms.tax_basis_total = D(sub)
    ms.tax_total = (D(band["vat"]), e["currency"])
    ms.grand_total = D(tot)
    ms.due_amount = D(tot)
    return doc.serialize(schema="FACTUR-X_BASIC-WL")


def _srgb_output_intent(w: pypdf.PdfWriter) -> None:
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    prof = DecodedStreamObject()
    prof.set_data(icc)
    prof[NameObject("/N")] = NumberObject(3)
    oi = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/OutputIntent"),
            NameObject("/S"): NameObject("/GTS_PDFA1"),
            NameObject("/OutputConditionIdentifier"): create_string_object("sRGB IEC61966-2.1"),
            NameObject("/Info"): create_string_object("sRGB IEC61966-2.1"),
            NameObject("/DestOutputProfile"): w._add_object(prof),
        }
    )
    w._root_object[NameObject("/OutputIntents")] = ArrayObject([w._add_object(oi)])


def _with_output_intent(pdf: bytes) -> bytes:
    w = pypdf.PdfWriter(clone_from=io.BytesIO(pdf))
    _srgb_output_intent(w)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def _flatten(pdf: bytes, dpi: int = 200) -> bytes:
    """Last resort for digital PDFs with unembedded fonts: re-render pages as images."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(pdf)
    pages = [p.render(scale=dpi / 72).to_pil().convert("RGB") for p in doc]
    out = io.BytesIO()
    pages[0].save(out, "PDF", save_all=True, append_images=pages[1:], resolution=dpi)
    return out.getvalue()


def _attach_json(pdf: bytes, name: str, payload: dict) -> bytes:
    w = pypdf.PdfWriter(clone_from=io.BytesIO(pdf))
    data = json.dumps(payload, ensure_ascii=False, indent=1).encode("utf-8")
    stream = DecodedStreamObject()
    stream.set_data(data)
    stream.update(
        {
            NameObject("/Type"): NameObject("/EmbeddedFile"),
            NameObject("/Subtype"): NameObject("/application#2Fjson"),
            NameObject("/Params"): DictionaryObject({NameObject("/Size"): NumberObject(len(data))}),
        }
    )
    ef = DictionaryObject(
        {NameObject("/F"): w._add_object(stream), NameObject("/UF"): w._add_object(stream)}
    )
    fname = create_string_object(name)
    spec = w._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Filespec"),
                NameObject("/F"): fname,
                NameObject("/UF"): fname,
                NameObject("/EF"): ef,
                NameObject("/AFRelationship"): NameObject("/Supplement"),
                NameObject("/Desc"): create_string_object(
                    "Audit record: extraction, evidence, flags, decision"
                ),
            }
        )
    )
    root = w._root_object
    names = root["/Names"]["/EmbeddedFiles"]["/Names"]
    for i in range(
        1, len(names), 2
    ):  # drafthorse writes /Alternative for "BASIC WL"; the profile wants /Data
        if names[i].get_object()["/F"] == "factur-x.xml":
            names[i].get_object()[NameObject("/AFRelationship")] = NameObject("/Data")
    names.extend([fname, spec])
    root["/AF"].get_object().append(spec)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def build(inv: dict, source_pdf: bytes, buyer: dict, flatten: bool = False) -> bytes:
    """invoice.json + original PDF -> PDF/A-3b bytes. Raises ValueError listing why it cannot."""
    p = problems(inv)
    if p:
        raise ValueError("; ".join(p))
    base = _flatten(source_pdf) if flatten else source_pdf
    pdf = attach_xml(
        _with_output_intent(base),
        to_xml(inv, buyer),
        level=PROFILE,
        metadata={
            "author": inv["extraction"]["issuer"]["name"],
            "title": f"Invoice {inv['extraction']['number']}",
            "subject": f"Archive copy of {inv['invoice_id']}",
            "creator": "invoice_triage",
        },
    )
    return _attach_json(pdf, f"{inv['invoice_id']}.audit.json", inv)
