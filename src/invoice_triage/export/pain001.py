"""SANDBOX pain.001.001.09 credit-transfer batch from approved 'pay' invoices only.

Not validated against the official XSD here (SIX/ISO files were not reachable): pass the XSD from the
bank or SIX to `validate_xsd`. Confirm version, transport (open banking or EBICS) and the debtor agent
with the bank. Structured addresses throughout (mandatory for all parties from Nov 2026).
"""

import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree as ET

from invoice_triage.export.invoice import clean_iban, clean_ref

NS = "urn:iso:std:iso:20022:tech:xsd:pain.001.001.09"
DEBTOR = {  # Elsinore Research AG, from the invoices' bill-to block; IBAN is a placeholder
    "name": "Elsinore Research AG",
    "street": "Austrasse",
    "house_number": "39",
    "zip": "4052",
    "city": "Basel",
    "country": "CH",
    "iban": "CH9300762011623852957",
}


def iban_valid(iban: str) -> bool:
    s = clean_iban(iban)
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", s):
        return False
    return int("".join(str(int(c, 36)) for c in s[4:] + s[:4])) % 97 == 1


def qr_iban(iban: str) -> bool:
    return clean_iban(iban)[4:9].isdigit() and 30000 <= int(clean_iban(iban)[4:9]) <= 31999


def mod10_ok(ref: str) -> bool:
    table, carry = [0, 9, 4, 6, 8, 2, 7, 1, 3, 5], 0
    for ch in ref[:-1]:
        carry = table[(carry + int(ch)) % 10]
    return (10 - carry) % 10 == int(ref[-1])


def rf_ok(ref: str) -> bool:
    return (
        bool(re.fullmatch(r"RF\d{2}[A-Z0-9]{1,21}", ref))
        and int("".join(str(int(c, 36)) for c in ref[4:] + ref[:4])) % 97 == 1
    )


def remittance(ref: str) -> tuple[str, str]:
    """('QRR'|'SCOR'|'USTRD', value). QRR only with 27 digits and a QR-IBAN (checked by caller)."""
    if re.fullmatch(r"\d{27}", ref) and mod10_ok(ref):
        return "QRR", ref
    if rf_ok(ref):
        return "SCOR", ref
    return "USTRD", ref


def _t(parent, tag, text=None):
    el = ET.SubElement(parent, tag)
    if text is not None:
        el.text = str(text)
    return el


def _party(parent, tag, name, a):
    p = _t(parent, tag)
    _t(p, "Nm", name[:70])
    adr = _t(p, "PstlAdr")
    for k, v in (
        ("StrtNm", a.get("street")),
        ("BldgNb", a.get("house_number")),
        ("PstCd", a.get("zip")),
        ("TwnNm", a.get("city")),
        ("Ctry", a.get("country")),
    ):
        if v:
            _t(adr, k, v)
    return p


def problems(inv: dict) -> list[str]:
    """Why an approved invoice cannot go into a bank file."""
    e, out = inv["extraction"], []
    pay, iss = e.get("payment") or {}, (e.get("issuer") or {})
    if inv["payment"]["status"] != "approved":
        out.append("not approved by a human")
    if inv["decision"] != "pay":
        out.append("decision is not_pay")
    if not iban_valid(pay.get("iban") or ""):
        out.append("creditor IBAN invalid")
    if not iss.get("name"):
        out.append("creditor name missing")
    a = iss.get("address") or {}
    if not (a.get("zip") and a.get("city") and a.get("country")):
        out.append("creditor address not structured (zip, city, country)")
    if not e.get("total") or e.get("currency") not in ("CHF", "EUR"):
        out.append("amount or currency missing")
    return out


def build(
    invoices: list[dict],
    execution_date: str,
    msg_id: str,
    debtor: dict = DEBTOR,
    now: str | None = None,
):
    """Returns (xml_bytes, skipped) where skipped is [(invoice_id, [problems])]."""
    ok, skipped = [], []
    for inv in invoices:
        p = problems(inv)
        (skipped.append((inv["invoice_id"], p)) if p else ok.append(inv))
    ET.register_namespace("", NS)
    doc = ET.Element(f"{{{NS}}}Document")
    ns = lambda t: f"{{{NS}}}{t}"
    root = ET.SubElement(doc, ns("CstmrCdtTrfInitn"))
    total = sum((Decimal(str(i["extraction"]["total"])) for i in ok), Decimal(0)).quantize(
        Decimal("0.01")
    )
    gh = ET.SubElement(root, ns("GrpHdr"))
    for t, v in (
        ("MsgId", msg_id),
        ("CreDtTm", now or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S")),
        ("NbOfTxs", len(ok)),
        ("CtrlSum", total),
    ):
        ET.SubElement(gh, ns(t)).text = str(v)
    ET.SubElement(ET.SubElement(gh, ns("InitgPty")), ns("Nm")).text = debtor["name"]
    # one PmtInf per currency (a batch has a single debit currency)
    for ccy in sorted({i["extraction"]["currency"] for i in ok}):
        grp = [i for i in ok if i["extraction"]["currency"] == ccy]
        ctrl = sum((Decimal(str(i["extraction"]["total"])) for i in grp), Decimal(0)).quantize(
            Decimal("0.01")
        )
        pi = ET.SubElement(root, ns("PmtInf"))
        for t, v in (
            ("PmtInfId", f"{msg_id}-{ccy}"),
            ("PmtMtd", "TRF"),
            ("BtchBookg", "true"),
            ("NbOfTxs", len(grp)),
            ("CtrlSum", ctrl),
        ):
            ET.SubElement(pi, ns(t)).text = str(v)
        ET.SubElement(ET.SubElement(pi, ns("ReqdExctnDt")), ns("Dt")).text = execution_date
        _party(pi, ns("Dbtr"), debtor["name"], debtor)
        ET.SubElement(
            ET.SubElement(ET.SubElement(pi, ns("DbtrAcct")), ns("Id")), ns("IBAN")
        ).text = clean_iban(debtor["iban"])
        for inv in grp:
            e = inv["extraction"]
            tx = ET.SubElement(pi, ns("CdtTrfTxInf"))
            pid = ET.SubElement(tx, ns("PmtId"))
            ET.SubElement(pid, ns("InstrId")).text = inv["invoice_id"]
            ET.SubElement(pid, ns("EndToEndId")).text = inv["invoice_id"]
            amt = ET.SubElement(ET.SubElement(tx, ns("Amt")), ns("InstdAmt"), Ccy=ccy)
            amt.text = str(Decimal(str(e["total"])).quantize(Decimal("0.01")))
            _party(tx, ns("Cdtr"), e["issuer"]["name"], e["issuer"]["address"])
            iban = clean_iban(e["payment"]["iban"])
            ET.SubElement(
                ET.SubElement(ET.SubElement(tx, ns("CdtrAcct")), ns("Id")), ns("IBAN")
            ).text = iban
            ref = clean_ref(e["payment"].get("reference"))
            kind, val = remittance(ref) if ref else ("USTRD", f"Invoice {e.get('number', '')}")
            if kind == "QRR" and not qr_iban(iban):
                kind, val = "USTRD", ref  # QR reference is only legal with a QR-IBAN
            rmt = ET.SubElement(tx, ns("RmtInf"))
            if kind == "USTRD":
                ET.SubElement(rmt, ns("Ustrd")).text = val[:140]
            else:
                cr = ET.SubElement(ET.SubElement(rmt, ns("Strd")), ns("CdtrRefInf"))
                cd = ET.SubElement(
                    ET.SubElement(ET.SubElement(cr, ns("Tp")), ns("CdOrPrtry")),
                    ns("Prtry" if kind == "QRR" else "Cd"),
                )
                cd.text = "QRR" if kind == "QRR" else "SCOR"
                ET.SubElement(cr, ns("Ref")).text = val
    ET.indent(doc)
    return ET.tostring(doc, encoding="utf-8", xml_declaration=True), skipped


def check_totals(xml: bytes) -> list[str]:
    """Self-check: control sums and counts add up. Not a schema validation."""
    root, errs = ET.fromstring(xml), []
    q = lambda el, t: el.find(f"{{{NS}}}{t}")
    cs = Decimal(q(q(root, "CstmrCdtTrfInitn"), "GrpHdr").find(f"{{{NS}}}CtrlSum").text)
    n = int(q(q(root, "CstmrCdtTrfInitn"), "GrpHdr").find(f"{{{NS}}}NbOfTxs").text)
    amts = [Decimal(a.text) for a in root.iter(f"{{{NS}}}InstdAmt")]
    if sum(amts, Decimal(0)) != cs:
        errs.append("group control sum != sum of amounts")
    if len(amts) != n:
        errs.append("NbOfTxs != number of transfers")
    return errs


def validate_xsd(xml: bytes, xsd_path: Path) -> list[str]:
    from lxml import etree

    schema = etree.XMLSchema(etree.parse(str(xsd_path)))
    schema.validate(etree.fromstring(xml))
    return [str(e) for e in schema.error_log]
