"""Ledger: one row per invoice, paid or not. CSV for machines, XLSX for people."""

import csv
import io
from pathlib import Path

from invoice_triage.export.invoice import clean_iban, clean_ref, decimal

COLUMNS = [
    "invoice_id",
    "source_file",
    "processed_at",
    "number",
    "issued_on",
    "due_on",
    "currency",
    "subtotal",
    "vat_total",
    "total",
    "issuer_name",
    "issuer_uid",
    "street",
    "house_number",
    "zip",
    "city",
    "country",
    "iban",
    "reference",
    "decision",
    "reason_codes",
    "flags",
    "needs_human",
    "evidence_source",
    "models_used",
    "reviewer",
    "review_action",
    "reviewed_at",
    "payment_status",
]
AMOUNTS = {"subtotal", "vat_total", "total"}


def row(inv: dict) -> dict:
    e = inv["extraction"]
    iss = e.get("issuer") or {}
    adr = iss.get("address") or {}
    pay = e.get("payment") or {}
    sub, tot = decimal(e.get("subtotal")), decimal(e.get("total"))
    vat = round(tot - sub, 2) if sub is not None and tot is not None else None
    ev = inv["evidence"]
    return {
        "invoice_id": inv["invoice_id"],
        "source_file": inv["source_file"],
        "processed_at": inv["processed_at"],
        "number": e.get("number"),
        "issued_on": e.get("issued_on"),
        "due_on": e.get("due_on"),
        "currency": e.get("currency"),
        "subtotal": sub,
        "vat_total": vat,
        "total": tot,
        "issuer_name": iss.get("name"),
        "issuer_uid": iss.get("uid"),
        "street": adr.get("street"),
        "house_number": adr.get("house_number"),
        "zip": adr.get("zip"),
        "city": adr.get("city"),
        "country": adr.get("country"),
        "iban": clean_iban(pay.get("iban")) or None,
        "reference": clean_ref(pay.get("reference")) or None,
        "decision": inv["decision"],
        "reason_codes": ";".join(inv["reason_codes"]),
        "flags": ";".join(f"{f.get('rule')}:{f['code']}" for f in inv["flags"]),
        "needs_human": str(inv["needs_human"]).lower(),
        "evidence_source": ";".join(
            f"{k}={v}"
            for k, v in ev.items()
            if k in ("iban", "reference", "total", "number", "issued_on")
        ),
        "models_used": ";".join(
            f"{m['name']}[{m.get('role')}]" + (f"@{m['prompt']}" if m.get("prompt") else "")
            for m in inv["models"]
        ),
        "reviewer": inv["review"]["reviewer"],
        "review_action": inv["review"]["action"],
        "reviewed_at": inv["review"]["reviewed_at"],
        "payment_status": inv["payment"]["status"],
    }


def write_csv(invoices: list[dict], path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, COLUMNS)
        w.writeheader()
        for inv in invoices:  # missing values stay empty, never "null"
            w.writerow({k: ("" if v is None else v) for k, v in row(inv).items()})


def write_xlsx(invoices: list[dict], path: Path | io.BytesIO) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "ledger"
    ws.append(COLUMNS)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{ws.cell(1, len(COLUMNS)).column_letter}{len(invoices) + 1}"
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for inv in invoices:
        ws.append([v for v in (row(inv)[c] for c in COLUMNS)])
    for ci, c in enumerate(COLUMNS, 1):
        if c in AMOUNTS:
            for r in range(2, len(invoices) + 2):
                ws.cell(r, ci).number_format = "#,##0.00"
        ws.column_dimensions[ws.cell(1, ci).column_letter].width = max(12, min(40, len(c) + 4))
    fills = {"pay": "C6EFCE", "not_pay": "FFC7CE"}  # green / red: readable at a glance for a clerk
    dc = COLUMNS.index("decision") + 1
    for r in range(2, len(invoices) + 2):
        fill = fills.get(str(ws.cell(r, dc).value))
        if fill:
            ws.cell(r, dc).fill = PatternFill("solid", start_color=fill, end_color=fill)
    wb.save(path)
