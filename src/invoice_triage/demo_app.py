"""Demo MVP: main's API unchanged, plus our export layer and the human-edit store under /layers/*.

    OUT_DIR=out DATA_DIR=data uv run uvicorn invoice_triage.demo_app:app --port 8000

All 200 test invoices appear in the frontend queue because main's API lists whatever is in
OUT_DIR/<split>/audit; this module only ADDS routes (main's api/app.py is not edited). Paying stays a human
action: /layers/invoices/{id}/approve refuses blacklisted, already-paid and injection-flagged invoices.
Nothing here is read by the Kaggle submission path.
"""

import csv
import io
import json
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from invoice_triage.api import app as main_api
from invoice_triage.export import ledger, pdfa3
from invoice_triage.export.invoice import PaymentBlocked, approve_payment, build
from invoice_triage.export.pain001 import DEBTOR
from invoice_triage.local.store import CorrectionStore

router = APIRouter(prefix="/layers", tags=["layers"])
_store: CorrectionStore | None = None


def store() -> CorrectionStore:
    global _store
    if _store is None:
        _store = CorrectionStore(main_api.OUT / "corrections.sqlite")
    return _store


def _audit(invoice_id: str) -> dict:
    path = main_api._audit_path(invoice_id)
    if path is None:
        raise HTTPException(404, "unknown invoice")
    return json.loads(path.read_text(encoding="utf-8"))


def _invoice(invoice_id: str) -> dict:
    pdf = main_api._pdf_path(invoice_id)
    return build(_audit(invoice_id), source_file=pdf.name if pdf else None)


@router.get("/invoices/{invoice_id}/invoice.json")
def invoice_json(invoice_id: str) -> dict:
    return _invoice(invoice_id)


@router.get("/ledger.csv")
def ledger_csv(split: str = "test") -> Response:
    rows = []
    for path in sorted((main_api.OUT / split / "audit").glob("*.json")):
        audit = json.loads(path.read_text(encoding="utf-8"))
        rows.append(ledger.row(build(audit)))
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=ledger.COLUMNS, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return Response(out.getvalue(), media_type="text/csv")


@router.get("/invoices/{invoice_id}/facturx.pdf")
def facturx_pdf(invoice_id: str) -> Response:
    pdf = main_api._pdf_path(invoice_id)
    if pdf is None:
        raise HTTPException(404, "no source PDF")
    try:
        data = pdfa3.build(_invoice(invoice_id), pdf.read_bytes(), DEBTOR)
    except ValueError as exc:  # e.g. the VAT split needs a human
        raise HTTPException(409, str(exc)) from exc
    return Response(data, media_type="application/pdf")


class Approve(BaseModel):
    reviewer: str


@router.post("/invoices/{invoice_id}/approve")
def approve(invoice_id: str, body: Approve) -> dict:
    """The human 'pay' click. Simulated: it only records the approval, no money moves."""
    try:
        inv = approve_payment(_invoice(invoice_id), body.reviewer)
    except PaymentBlocked as exc:
        raise HTTPException(409, str(exc)) from exc
    with (main_api.OUT / "layers_payments.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"invoice_id": invoice_id, **inv["review"]}, ensure_ascii=False) + "\n")
    return {
        "invoice_id": invoice_id,
        "payment": inv["payment"],
        "review": inv["review"],
        "simulated": True,
    }


class Edit(BaseModel):
    field: str
    value: object
    reviewer: str


@router.post("/invoices/{invoice_id}/edits", status_code=201)
def add_edit(invoice_id: str, body: Edit) -> dict:
    audit = _audit(invoice_id)
    ext = audit.get("extraction") or {}
    old = ext
    for key in body.field.split("."):
        old = old.get(key) if isinstance(old, dict) else None
    edit_id = store().record_edit(
        invoice_id, body.field, old, body.value, reviewer=body.reviewer,
        prompt_version=(audit.get("models") or [{}])[0].get("prompt"),
        model_revision=(audit.get("models") or [{}])[0].get("name"),
    )  # fmt: skip
    return {
        "id": edit_id,
        "locked": store().locked_fields(invoice_id),
        "at": datetime.now(UTC).isoformat(),
    }


@router.get("/invoices/{invoice_id}/edits")
def get_edits(invoice_id: str) -> dict:
    return {"locked": store().locked_fields(invoice_id)}


app = main_api.app
app.include_router(router)
