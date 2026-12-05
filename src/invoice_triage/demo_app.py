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

import pandas as pd
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from invoice_triage.api import app as main_api
from invoice_triage.decide.explain import explain
from invoice_triage.export import ledger, pdfa3, reconstruct
from invoice_triage.export.invoice import HARD_BLOCKS, PaymentBlocked, approve_payment, build
from invoice_triage.export.pain001 import DEBTOR
from invoice_triage.local.store import CorrectionStore
from invoice_triage.validate.rules import decide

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


def _revalidate(extraction: dict) -> tuple[str, list[dict]]:
    """Run the rulebook again on corrected fields: (disposition, flags)."""
    rec = main_api._records()
    disposition, rules = decide(extraction, rec)
    return disposition, explain(rules, extraction, rec)


def _corrected(invoice_id: str) -> dict:
    """The audit with the human's confirmed edits pinned in and the rulebook re-run on them.

    Hard blocks (blacklisted vendor, already paid, injection) found on what the invoice printed
    stay, even when an edit would clear them: a correction can fix a misread digit, it must not
    be a way around a block. The scored submission never goes through here.
    """
    audit = _audit(invoice_id)
    fixed, locked = store().apply_locks(invoice_id, audit.get("extraction") or {})
    if not locked:
        return audit
    disposition, flags = _revalidate(fixed)
    codes = {f["code"] for f in flags}
    kept = [f for f in audit.get("flags") or [] if f.get("code") in HARD_BLOCKS - codes]
    flags = flags + kept
    if kept:
        disposition = "not_pay"
    return {
        **audit,
        "extraction": fixed,
        "disposition": disposition,
        "flags": flags,
        "human_corrected": locked,
    }


def _invoice(invoice_id: str) -> dict:
    pdf = main_api._pdf_path(invoice_id)
    audit = _corrected(invoice_id)
    inv = build(audit, source_file=pdf.name if pdf else None)
    inv["corrections"] = audit.get("human_corrected", [])
    return inv


@router.get("/invoices/{invoice_id}/invoice.json")
def invoice_json(invoice_id: str) -> dict:
    return _invoice(invoice_id)


def _ids(split: str) -> list[str]:
    """Audited invoice ids of one split, or of all of them ("all": test, train, uploads)."""
    splits = main_api.SPLITS if split == "all" else (split,)
    if any(s not in main_api.SPLITS for s in splits):
        raise HTTPException(404, "unknown split")
    return sorted({p.stem for s in splits for p in (main_api.OUT / s / "audit").glob("*.json")})


def _ledger_invoices(split: str) -> list[dict]:
    """Every invoice, paid or refused, with the human's corrections applied and the rulebook re-run."""
    return [_invoice(i) for i in _ids(split)]


@router.get("/export/submission.csv")
def submission_csv(split: str = "test") -> Response:
    """The Kaggle file: id, extraction (JSON), disposition. Straight from the pipeline's audit files.

    Human corrections are NOT applied here: the scored file is what the pipeline answered.
    """
    rows = []
    for invoice_id in _ids(split):
        audit = _audit(invoice_id)
        rows.append(
            {
                "id": invoice_id,
                "extraction": json.dumps(audit.get("extraction") or {}, ensure_ascii=False),
                "disposition": audit.get("disposition"),
            }
        )
    body = pd.DataFrame(rows, columns=["id", "extraction", "disposition"]).to_csv(index=False)
    return Response(body, media_type="text/csv")


@router.get("/ledger.csv")
def ledger_csv(split: str = "test") -> Response:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=ledger.COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for inv in _ledger_invoices(split):
        writer.writerow({k: ("" if v is None else v) for k, v in ledger.row(inv).items()})
    return Response(out.getvalue(), media_type="text/csv")


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/ledger.xlsx")
def ledger_xlsx(split: str = "test") -> Response:
    buf = io.BytesIO()
    ledger.write_xlsx(_ledger_invoices(split), buf)
    return Response(buf.getvalue(), media_type=XLSX)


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


def _lines(invoice_id: str) -> dict | None:
    """Reconciled line items written by `run_layers --lines`, when there are any for this invoice."""
    for path in main_api.OUT.glob(f"**/layers/invoices/{invoice_id}.json"):
        return json.loads(path.read_text(encoding="utf-8")).get("lines")
    return None


@router.get("/invoices/{invoice_id}/reconstructed.pdf")
def reconstructed_pdf(invoice_id: str) -> Response:
    """The invoice redrawn from the corrected data (lines, VAT, Swiss QR bill) as PDF/A-3 with Factur-X XML."""
    inv, lines = _invoice(invoice_id), _lines(invoice_id)
    try:
        data = pdfa3.build(inv, reconstruct.reconstruct(inv, DEBTOR, lines), DEBTOR, lines=lines)
    except ValueError as exc:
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
