"""PDF/A-3b archive file per invoice: original invoice + Factur-X XML + our audit JSON.

Uses drafthorse (Apache-2.0, XSD-validated serialisation) for the XML and PDF attachment. The XML is
the Factur-X BASIC WL profile because we extract totals and VAT, not invoice lines. Reference reading
only: the GPL-3 E-Rechnung REST API (mapping ideas), horstoeko/zugferd (PHP, not used).

Archive format, not a bank instruction. Do not claim conformance without running a validator
(`verapdf --flavour 3b` for the PDF, the Factur-X schematron for the XML).
"""

import hashlib
import io
import json
from decimal import Decimal

import pypdf
from drafthorse.models.accounting import ApplicableTradeTax
from drafthorse.models.document import Document
from drafthorse.models.party import TaxRegistration
from drafthorse.models.payment import PaymentMeans, PaymentTerms
from drafthorse.models.tradelines import LineItem
from drafthorse.pdf import attach_xml
from PIL import ImageCms
from pypdf.generic import (
    ArrayObject,
    ByteStringObject,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
    create_string_object,
)

from invoice_triage.export.bexio import vat_bands
from invoice_triage.export.invoice import clean_iban, decimal
from invoice_triage.extract.lines import tax_bands

PROFILE = "BASIC WL"
GUIDELINE = "urn:factur-x.eu:1p0:basicwl"
GUIDELINE_EN = "urn:cen.eu:en16931:2017"
PROFILE_EN = "EN 16931"
D = lambda v: Decimal(str(v)).quantize(Decimal("0.01"))


def use_lines(lines: dict | None) -> bool:
    return bool(lines and lines.get("lines") and lines.get("check", {}).get("ok"))


def problems(inv: dict, lines: dict | None = None) -> list[str]:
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
    if not use_lines(lines) and not vat_bands(decimal(e.get("subtotal")), decimal(e.get("total"))):
        out.append("VAT band not derivable (needs a human)")
    return out


def to_xml(inv: dict, buyer: dict, lines: dict | None = None) -> bytes:
    """Factur-X BASIC WL from invoice.json. Per-rate base is NET (the donor builder wrote gross: wrong)."""
    from datetime import date

    e = inv["extraction"]
    iss, adr, pay = e["issuer"], e["issuer"].get("address") or {}, e.get("payment") or {}
    sub, tot = decimal(e["subtotal"]), decimal(e["total"])
    full = use_lines(
        lines
    )  # lines that reconcile to the invoice totals -> EN 16931 with line items
    bands = (
        [{**b, "net": b["net"]} for b in tax_bands(lines["lines"])]
        if full
        else [vat_bands(sub, tot)[0] | {"vat": vat_bands(sub, tot)[0]["vat"]}]
    )
    doc = Document()
    doc.context.guideline_parameter.id = GUIDELINE_EN if full else GUIDELINE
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
    if full:
        for ln in lines["lines"]:
            li = LineItem()
            li.document.line_id = ln["line_id"]
            li.product.name = ln["description"] or ln["code"] or "Item"
            if ln["code"]:
                li.product.seller_assigned_id = ln["code"]
            qty = Decimal(str(ln["quantity"] if ln["quantity"] is not None else 1))
            net = Decimal(str(ln["net_amount"]))
            price = (
                Decimal(str(ln["unit_price"]))
                if ln["unit_price"] is not None
                else (net / qty if qty else net)
            )
            li.agreement.net.amount = price.quantize(Decimal("0.0001"))
            li.agreement.net.basis_quantity = (Decimal(1), ln["unit_code"])
            li.delivery.billed_quantity = (qty, ln["unit_code"])
            li.settlement.trade_tax.type_code = "VAT"
            li.settlement.trade_tax.category_code = "S" if ln["vat_rate"] > 0 else "Z"
            li.settlement.trade_tax.rate_applicable_percent = D(ln["vat_rate"])
            li.settlement.monetary_summation.total_amount = D(net)
            doc.trade.items.add(li)
    for band in bands:
        tax = ApplicableTradeTax()
        tax.calculated_amount = D(band["vat"])
        tax.basis_amount = D(band["net"])  # net, so the bands sum to TaxBasisTotalAmount
        tax.type_code = "VAT"
        tax.category_code = "S" if band["rate"] > 0 else "Z"
        tax.rate_applicable_percent = D(band["rate"])
        st.trade_tax.add(tax)
    band = {"vat": sum((b["vat"] for b in bands), 0.0), "net": sum((b["net"] for b in bands), 0.0)}
    ms = st.monetary_summation
    ms.line_total = D(sub)
    ms.charge_total = D(0)
    ms.allowance_total = D(0)
    ms.tax_basis_total = D(sub)
    ms.tax_total = (D(band["vat"]), e["currency"])
    grand = D(sub) + D(band["vat"]) if full else D(tot)
    ms.grand_total = grand
    ms.due_amount = grand
    return doc.serialize(schema="FACTUR-X_EN16931" if full else "FACTUR-X_BASIC-WL")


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


def _audit_spec(w: pypdf.PdfWriter, name: str, data: bytes):
    stream = DecodedStreamObject()
    stream.set_data(data)
    stream.update(
        {
            NameObject("/Type"): NameObject("/EmbeddedFile"),
            NameObject("/Subtype"): NameObject(
                "/application/json"
            ),  # pypdf escapes the slash itself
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
    return fname, spec


def _finish(pdf: bytes, name: str, payload: dict, attach: bool) -> bytes:
    """Fix the Factur-X relationship and the trailer ID; optionally embed the audit JSON as a second file."""
    w = pypdf.PdfWriter(clone_from=io.BytesIO(pdf))
    data = json.dumps(payload, ensure_ascii=False, indent=1).encode("utf-8")
    root = w._root_object
    names = root["/Names"]["/EmbeddedFiles"]["/Names"]
    for i in range(
        1, len(names), 2
    ):  # drafthorse writes /Alternative for BASIC WL; Factur-X wants /Data
        if names[i].get_object()["/F"] == "factur-x.xml":
            names[i].get_object()[NameObject("/AFRelationship")] = NameObject("/Data")
    if attach:
        fname, spec = _audit_spec(w, name, data)
        names.extend([fname, spec])
        root["/AF"].get_object().append(spec)
    ident = ByteStringObject(
        hashlib.md5(pdf + data).digest()
    )  # ISO 19005-3 6.1.3: trailer needs /ID
    w._file_identifiers = ArrayObject([ident, ident])
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def build(
    inv: dict,
    source_pdf: bytes,
    buyer: dict,
    flatten: bool = False,
    lines: dict | None = None,
    audit_attachment: bool = False,
) -> bytes:
    """invoice.json + original PDF -> PDF/A-3b bytes. Raises ValueError listing why it cannot.

    With reconciled `lines` (extract.lines.extract_lines) the XML is EN 16931 with every line;
    otherwise BASIC WL (totals only). By default the PDF carries exactly ONE attachment, factur-x.xml, as
    French/EU Factur-X platforms expect; `audit_attachment=True` adds the audit JSON as a second file."""
    p = problems(inv, lines)
    if p:
        raise ValueError("; ".join(p))
    base = _flatten(source_pdf) if flatten else source_pdf
    pdf = attach_xml(
        _with_output_intent(base),
        to_xml(inv, buyer, lines),
        level=PROFILE_EN if use_lines(lines) else PROFILE,
        metadata={
            "author": inv["extraction"]["issuer"]["name"],
            "title": f"Invoice {inv['extraction']['number']}",
            "subject": f"Archive copy of {inv['invoice_id']}",
            "creator": "invoice_triage",
        },
    )
    audit = {**inv, "lines": lines} if lines else inv
    return _finish(pdf, f"{inv['invoice_id']}.audit.json", audit, audit_attachment)
