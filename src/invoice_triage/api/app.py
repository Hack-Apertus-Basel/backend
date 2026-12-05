"""FastAPI service for the triage UI (contract: frontend docs/api-contract.md).

  uv run uvicorn invoice_triage.api.app:app --port 8000      (or: make api)

It serves the audit files the pipeline wrote (out/<split>/audit/*.json), renders page images,
runs the pipeline on an uploaded invoice, and appends human reviews to an audit log.
Everything stays on this machine except the Apertus call (Swiss-hosted Keera gateway).
"""

import io
import json
import logging
import os
import re
import threading
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from PIL import Image
from pydantic import BaseModel

from invoice_triage.enrich.customer import customer_vat
from invoice_triage.ingest.render import render_pages
from invoice_triage.learn.feedback import Feedback
from invoice_triage.normalise.reconcile import ocr_text
from invoice_triage.validate.rules import Records

DATA = Path(os.environ.get("DATA_DIR", "data"))
OUT = Path(os.environ.get("OUT_DIR", "out"))
SPLITS = os.environ.get("API_SPLITS", "test,train,uploads").split(",")
UPLOADS = DATA / "uploads"
REVIEW_LOG = OUT / "review_log.jsonl"


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """Build the address book in the background at start, so the first Vendors page is quick."""

    def warm() -> None:
        try:
            _book().build()
        except Exception:
            logging.getLogger(__name__).exception("could not build the address book at start")

    threading.Thread(target=warm, daemon=True).start()
    yield


app = FastAPI(title="Invoice triage API", version="1.0", lifespan=_lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


def _audit_path(invoice_id: str) -> Path | None:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", invoice_id):
        return None
    for split in SPLITS:
        p = OUT / split / "audit" / f"{invoice_id}.json"
        if p.exists():
            return p
    return None


def _pdf_path(invoice_id: str) -> Path | None:
    for folder in ("test", "train", "uploads"):
        p = DATA / folder / f"{invoice_id}.pdf"
        if p.exists():
            return p
    return None


def _evidence(invoice_id: str, ext: dict, qr: dict | None) -> dict:
    """Where each value was read: the OCR box that contains it, or the QR bill."""
    prep_path = DATA / "cache" / "prepare" / f"{invoice_id}.json"
    if not prep_path.exists():
        return {}
    prep = json.loads(prep_path.read_text(encoding="utf-8"))
    sizes = prep.get("size") or []  # bbox is returned as fractions of the page (0..1)
    issuer, addr, pay = (
        ext.get("issuer") or {},
        (ext.get("issuer") or {}).get("address") or {},
        ext.get("payment") or {},
    )
    fields = {
        "number": ext.get("number"),
        "issued_on": ext.get("issued_on"),
        "due_on": ext.get("due_on"),
        "currency": ext.get("currency"),
        "subtotal": ext.get("subtotal"),
        "total": ext.get("total"),
        "issuer.name": issuer.get("name"),
        "issuer.uid": issuer.get("uid"),
        "issuer.address.street": addr.get("street"),
        "issuer.address.zip": addr.get("zip"),
        "issuer.address.city": addr.get("city"),
        "payment.iban": pay.get("iban"),
        "payment.reference": pay.get("reference"),
    }

    def key(s: str) -> str:
        return re.sub(r"[\s'’.,\-]", "", str(s)).lower()

    out = {}
    for path, value in fields.items():
        if value is None:
            continue
        if isinstance(value, float):
            needles = [key(f"{value:.2f}")]
        elif path in ("issued_on", "due_on"):
            y, m, d = str(value).split("-")
            needles = [key(f"{d}.{m}.{y}"), key(f"{d}.{m}.{y[2:]}"), key(value)]
        else:
            needles = [key(value)]
        hit = None
        for page_no, boxes in enumerate(prep.get("ocr_boxes") or [], 1):
            for b in boxes:
                if any(n and n in key(b["text"]) for n in needles):
                    w, h = sizes[page_no - 1] if page_no - 1 < len(sizes) else (1, 1)
                    x0, y0, x1, y1 = b["box"]
                    bbox = [round(x0 / w, 4), round(y0 / h, 4), round(x1 / w, 4), round(y1 / h, 4)]
                    hit = {"text": b["text"], "page": page_no, "bbox": bbox, "source": "ocr"}
                    break
            if hit:
                break
        if hit is None and qr and path in ("payment.iban", "payment.reference", "total"):
            qv = {
                "payment.iban": qr.get("iban"),
                "payment.reference": qr.get("reference"),
                "total": qr.get("amount"),
            }[path]
            if (
                qv is not None
                and key(qv) == key(value if not isinstance(value, float) else f"{value:.2f}")
                or (path == "total" and qv is not None and abs(qv - value) < 0.005)
            ):
                hit = {"text": str(qv), "page": None, "bbox": None, "source": "qr"}
        if hit:
            out[path] = hit
    return out


def _customer_vat(invoice_id: str, ext: dict) -> dict:
    prep_path = DATA / "cache" / "prepare" / f"{invoice_id}.json"
    if not prep_path.exists():
        return {"value": None, "ours": None}
    prep = json.loads(prep_path.read_text(encoding="utf-8"))
    return customer_vat(ocr_text(prep), (ext.get("issuer") or {}).get("uid"))


def _result(audit: dict, request: Request | None = None) -> dict:
    invoice_id = audit["id"]
    n_pages = audit.get("n_pages") or 0
    base = str(request.base_url).rstrip("/") if request else ""
    return {
        "id": invoice_id,
        "page_images": [
            f"{base}/invoices/{invoice_id}/pages/{i}.png" for i in range(1, n_pages + 1)
        ],
        "extraction": audit.get("extraction") or {},
        "evidence": _evidence(invoice_id, audit.get("extraction") or {}, audit.get("qr_bill")),
        "flags": audit.get("flags") or [],
        "disposition": audit.get("disposition"),
        "reason": audit.get("reason"),
        "models": audit.get("models") or [],
        "notes": audit.get("notes") or [],
        "customer_vat": _customer_vat(invoice_id, audit.get("extraction") or {}),
    }


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/invoices")
def list_invoices(split: str | None = None) -> list[dict]:
    rows = []
    for s in [split] if split else SPLITS:
        for p in sorted((OUT / s / "audit").glob("*.json")):
            a = json.loads(p.read_text(encoding="utf-8"))
            rows.append(
                {
                    "id": a["id"],
                    "issuer_name": ((a.get("extraction") or {}).get("issuer") or {}).get("name"),
                    "disposition": a.get("disposition"),
                    "flag_count": len(a.get("flags") or []),
                    "flag_codes": [f["code"] for f in a.get("flags") or []],
                    "due_on": (a.get("extraction") or {}).get("due_on"),
                    "total": (a.get("extraction") or {}).get("total"),
                    "currency": (a.get("extraction") or {}).get("currency"),
                    "split": s,
                }
            )
    return rows


@app.get("/invoices/{invoice_id}")
def get_invoice(invoice_id: str, request: Request) -> dict:
    path = _audit_path(invoice_id)
    if path is None:
        raise HTTPException(404, "unknown invoice")
    audit = json.loads(path.read_text(encoding="utf-8"))
    return {**_result(audit, request), "category": _book().invoice_category(audit)}


@lru_cache(maxsize=64)
def _page_png(invoice_id: str, page: int) -> bytes:
    pdf = _pdf_path(invoice_id)
    if pdf is None:
        raise HTTPException(404, "no document")
    pages = render_pages(pdf, dpi=110)
    if not 1 <= page <= len(pages):
        raise HTTPException(404, "no such page")
    buf = io.BytesIO()
    pages[page - 1].save(buf, "PNG", optimize=True)
    return buf.getvalue()


@app.get("/invoices/{invoice_id}/pages/{page}.png")
def page_image(invoice_id: str, page: int) -> Response:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", invoice_id):
        raise HTTPException(404, "unknown invoice")
    return Response(_page_png(invoice_id, page), media_type="image/png")


@lru_cache(maxsize=1)
def _records() -> Records:
    return Records.load(DATA / "elsinore.sqlite")


@app.post("/invoices")
async def upload_invoice(request: Request, file: Annotated[UploadFile, File()]) -> dict:
    from invoice_triage.run import process  # heavy imports only when needed

    raw = await file.read()
    if len(raw) > 25 * 1024 * 1024:
        raise HTTPException(413, "file too large")
    invoice_id = "up-" + uuid.uuid4().hex[:12]
    UPLOADS.mkdir(parents=True, exist_ok=True)
    pdf = UPLOADS / f"{invoice_id}.pdf"
    if raw[:4] == b"%PDF":
        pdf.write_bytes(raw)
    else:
        try:
            Image.open(io.BytesIO(raw)).convert("RGB").save(pdf, "PDF", resolution=200)
        except Exception as exc:
            raise HTTPException(415, "send a PDF or an image") from exc
    try:
        audit = process(pdf, _records(), None, True, feedback=Feedback(OUT))
    except Exception as exc:
        raise HTTPException(502, f"The pipeline could not process this file: {exc}") from exc
    out_dir = OUT / "uploads" / "audit"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{invoice_id}.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return _result(audit, request)


@app.get("/invoices/{invoice_id}/reviews")
def reviews(invoice_id: str) -> list[dict]:
    if _audit_path(invoice_id) is None:
        raise HTTPException(404, "unknown invoice")
    if not REVIEW_LOG.exists():
        return []
    rows = [
        json.loads(line)
        for line in REVIEW_LOG.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    rows = [r for r in rows if r.get("id") == invoice_id]
    return [
        {k: r.get(k) for k in ("action", "disposition", "note", "at", "by")} for r in reversed(rows)
    ]


def _supplier_keys(invoice_id: str) -> dict:
    path = _audit_path(invoice_id)
    ext = json.loads(path.read_text(encoding="utf-8")).get("extraction") or {} if path else {}
    return {
        "uid": (ext.get("issuer") or {}).get("uid"),
        "iban": (ext.get("payment") or {}).get("iban"),
    }


class Review(BaseModel):
    action: str
    disposition: str | None = None
    note: str | None = None
    by: str | None = None


@app.post("/invoices/{invoice_id}/review", status_code=204)
def review(invoice_id: str, body: Review) -> Response:
    if _audit_path(invoice_id) is None:
        raise HTTPException(404, "unknown invoice")
    if body.action == "feedback":
        note = (body.note or "").strip()
        if body.disposition is not None or not note or len(note) > 2000:
            raise HTTPException(
                422, "Feedback needs a comment of 1–2,000 characters and no payment decision."
            )
        body.note = note
    elif body.action not in ("confirm", "override") or body.disposition not in ("pay", "not_pay"):
        raise HTTPException(422, "bad review")
    REVIEW_LOG.parent.mkdir(parents=True, exist_ok=True)
    with REVIEW_LOG.open("a", encoding="utf-8") as fh:
        fh.write(
            json.dumps(
                {
                    "id": invoice_id,
                    "at": datetime.now(UTC).isoformat(),
                    **body.model_dump(),
                    **_supplier_keys(invoice_id),  # for the feedback loop
                }
            )
            + "\n"
        )
    return Response(status_code=204)


class Correction(BaseModel):
    field: str
    before: str | None = None
    after: str | None = None
    by: str | None = None


@app.post("/invoices/{invoice_id}/corrections", status_code=204)
def correction(invoice_id: str, body: Correction) -> Response:
    """A person changed an extracted field. Stored for the feedback loop (learn/feedback.py):
    the supplier's next invoice gets it as OCR memory and as an example in Apertus's prompt."""
    path = _audit_path(invoice_id)
    if path is None:
        raise HTTPException(404, "unknown invoice")
    ext = json.loads(path.read_text(encoding="utf-8")).get("extraction") or {}
    issuer, payment = ext.get("issuer") or {}, ext.get("payment") or {}
    uid, iban = issuer.get("uid"), payment.get("iban")
    if body.field == "supplier.uid" and body.after:
        uid = body.after
    if body.field == "payment.iban" and body.after:
        iban = body.after
    Feedback(OUT).record(
        {
            "id": invoice_id,
            "at": datetime.now(UTC).isoformat(),
            **body.model_dump(),
            "uid": uid,
            "iban": iban,
        }
    )
    return Response(status_code=204)


# ---------------- Suppliers, Zefix and bill categories ----------------
from invoice_triage.enrich.address_book import EDITABLE, AddressBook, append_change
from invoice_triage.enrich.categories import NAMES as CATEGORY_NAMES
from invoice_triage.enrich.zefix import Zefix


def _book() -> AddressBook:
    return AddressBook(DATA, OUT, SPLITS)


def _zefix() -> Zefix:
    return Zefix(OUT / "zefix_cache.json")


def _vendor(vendor_id: str) -> tuple[AddressBook, dict]:
    book = _book()
    built = book.build()
    for e in built["vendors"]:
        if e["id"] == vendor_id:
            return book, e
    raise HTTPException(404, "unknown vendor")


@app.get("/vendors")
def list_vendors() -> dict:
    """The address book: every supplier from the records and from the invoices read."""
    book = _book()
    built = book.build()
    return {
        "vendors": [book.summary(e) for e in built["vendors"]],
        "duplicates": built["duplicates"],
        "period": built["period"],
        "zefix_configured": _zefix().configured,
    }


@app.get("/vendors/{vendor_id}")
def get_vendor(vendor_id: str) -> dict:
    book, e = _vendor(vendor_id)
    return book.detail(e)


@app.get("/vendors/{vendor_id}/zefix")
def vendor_zefix(vendor_id: str, refresh: bool = False) -> dict:
    _, e = _vendor(vendor_id)
    return _zefix().check(e.get("name"), e.get("uid"), refresh)


class Change(BaseModel):
    field: str
    value: str | None
    by: str | None = None
    note: str | None = None


@app.post("/vendors/{vendor_id}/changes")
def change_vendor(vendor_id: str, body: Change) -> dict:
    """Record a change to a supplier. The ERP records are not touched; changes are logged."""
    _, e = _vendor(vendor_id)
    if body.field not in EDITABLE:
        raise HTTPException(422, f"field must be one of {', '.join(EDITABLE)}")
    if body.field == "category" and body.value not in CATEGORY_NAMES:
        raise HTTPException(422, "unknown category")
    return append_change(
        OUT / "vendor_changes.jsonl",
        {
            "target": "vendor",
            "id": vendor_id,
            "field": body.field,
            "old": e.get(body.field),
            "new": body.value,
            "by": body.by,
            "note": body.note,
        },
    )


@app.get("/invoices/{invoice_id}/zefix")
def invoice_zefix(invoice_id: str, refresh: bool = False) -> dict:
    path = _audit_path(invoice_id)
    if path is None:
        raise HTTPException(404, "unknown invoice")
    iss = (json.loads(path.read_text(encoding="utf-8")).get("extraction") or {}).get("issuer") or {}
    return _zefix().check(iss.get("name"), iss.get("uid"), refresh)


@app.get("/invoices/{invoice_id}/category")
def invoice_category(invoice_id: str) -> dict:
    path = _audit_path(invoice_id)
    if path is None:
        raise HTTPException(404, "unknown invoice")
    return _book().invoice_category(json.loads(path.read_text(encoding="utf-8")))


@app.post("/invoices/{invoice_id}/category")
def set_invoice_category(invoice_id: str, body: Change) -> dict:
    path = _audit_path(invoice_id)
    if path is None:
        raise HTTPException(404, "unknown invoice")
    if body.value not in CATEGORY_NAMES:
        raise HTTPException(422, "unknown category")
    old = _book().invoice_category(json.loads(path.read_text(encoding="utf-8")))["category"]
    return append_change(
        OUT / "vendor_changes.jsonl",
        {
            "target": "invoice",
            "id": invoice_id,
            "field": "category",
            "old": old,
            "new": body.value,
            "by": body.by,
            "note": body.note,
        },
    )


@app.get("/categories")
def categories() -> dict:
    book = _book()
    built = book.build()
    return {
        "categories": book.categories(built),
        "names": CATEGORY_NAMES,
        "period": built["period"],
    }


# ---------- supplier behaviour and "worth a look" signals (never change the decision) ----------
from invoice_triage.enrich import behaviour


def _prep_text(invoice_id: str) -> str:
    p = DATA / "cache" / "prepare" / f"{invoice_id}.json"
    return ocr_text(json.loads(p.read_text(encoding="utf-8"))) if p.exists() else ""


@app.get("/vendors/{vendor_id}/behaviour")
def vendor_behaviour(vendor_id: str) -> dict:
    _, e = _vendor(vendor_id)
    return behaviour.profile(e)


@app.get("/invoices/{invoice_id}/watch")
def invoice_watch(invoice_id: str) -> dict:
    path = _audit_path(invoice_id)
    if path is None:
        raise HTTPException(404, "unknown invoice")
    audit = json.loads(path.read_text(encoding="utf-8"))
    book = _book()
    e = next(
        (v for v in book.build()["vendors"] if any(i["id"] == invoice_id for i in v["invoices"])),
        None,
    )
    if e is None:
        return {"vendor_id": None, "vendor_name": None, "signals": [], "profile": None}
    ext = audit.get("extraction") or {}
    inv = {
        "id": invoice_id,
        **{k: ext.get(k) for k in ("number", "issued_on", "due_on", "total", "currency")},
    }
    cat = book.invoice_category(audit)["category"]
    return {
        "vendor_id": e["id"],
        "vendor_name": e.get("display_name") or e.get("name"),
        "signals": behaviour.signals(inv, e, _prep_text(invoice_id), cat),
        "profile": behaviour.profile(e),
    }
