"""API contract tests on a temporary audit folder (no model calls)."""

import json

import pytest
from fastapi.testclient import TestClient

from invoice_triage.api import app as api


@pytest.fixture
def client(tmp_path, monkeypatch):
    audit = tmp_path / "out" / "test" / "audit"
    audit.mkdir(parents=True)
    (audit / "doc-000000000001.json").write_text(
        json.dumps(
            {
                "id": "doc-000000000001",
                "disposition": "not_pay",
                "n_pages": 1,
                "extraction": {"issuer": {"name": "Acme AG"}, "total": 10.0, "currency": "CHF"},
                "flags": [
                    {
                        "code": "iban_missing",
                        "rule": "R6",
                        "severity": "block",
                        "message": "The invoice shows no IBAN to pay to.",
                        "fix": "Ask the vendor.",
                    }
                ],
                "reason": "x",
                "models": [],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(api, "OUT", tmp_path / "out")
    monkeypatch.setattr(api, "DATA", tmp_path / "data")
    monkeypatch.setattr(api, "SPLITS", ["test"])
    monkeypatch.setenv("ZEFIX_ENABLED", "false")  # tests never call Zefix
    monkeypatch.setattr(api, "REVIEW_LOG", tmp_path / "out" / "review.jsonl")
    return TestClient(api.app)


def test_list_and_detail(client):
    rows = client.get("/invoices").json()
    assert rows[0]["id"] == "doc-000000000001" and rows[0]["flag_count"] == 1
    d = client.get("/invoices/doc-000000000001").json()
    assert d["disposition"] == "not_pay"
    assert d["flags"][0]["fix"] and d["flags"][0]["rule"] == "R6"
    assert d["page_images"][0].endswith("/invoices/doc-000000000001/pages/1.png")


def test_unknown_and_bad_ids(client):
    assert client.get("/invoices/doc-nope").status_code == 404
    assert client.get("/invoices/..%2Fsecret").status_code == 404


def test_review_is_logged(client, tmp_path):
    r = client.post(
        "/invoices/doc-000000000001/review",
        json={"action": "override", "disposition": "pay", "note": "called vendor"},
    )
    assert r.status_code == 204
    assert "called vendor" in (tmp_path / "out" / "review.jsonl").read_text(encoding="utf-8")
    bad = client.post(
        "/invoices/doc-000000000001/review", json={"action": "x", "disposition": "pay"}
    )
    assert bad.status_code == 422


def test_reviews_newest_first(client):
    for note in ("first", "second"):
        client.post(
            "/invoices/doc-000000000001/review",
            json={"action": "confirm", "disposition": "not_pay", "note": note, "by": "clerk"},
        )
    rows = client.get("/invoices/doc-000000000001/reviews").json()
    assert [r["note"] for r in rows] == ["second", "first"] and rows[0]["by"] == "clerk"


def test_feedback_is_logged_without_replacing_the_decision(client):
    invoice = "/invoices/doc-000000000001"
    confirmed = {"action": "confirm", "disposition": "not_pay", "by": "clerk"}
    assert client.post(f"{invoice}/review", json=confirmed).status_code == 204
    feedback = {"action": "feedback", "disposition": None, "note": " Check the QR bill. "}
    assert client.post(f"{invoice}/review", json=feedback).status_code == 204
    assert client.post(
        f"{invoice}/review", json={**feedback, "disposition": "pay"}
    ).status_code == 422
    assert client.post(f"{invoice}/review", json={**feedback, "note": " "}).status_code == 422

    latest_feedback, decision = client.get(f"{invoice}/reviews").json()
    assert latest_feedback["action"] == "feedback" and latest_feedback["disposition"] is None
    assert latest_feedback["note"] == "Check the QR bill."
    assert decision["action"] == "confirm" and decision["disposition"] == "not_pay"


def test_upload_error_has_reason(client, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("database missing")

    monkeypatch.setattr(api, "_records", boom)
    r = client.post("/invoices", files={"file": ("x.pdf", b"%PDF-1.4 test", "application/pdf")})
    assert r.status_code == 502 and "database missing" in r.json()["detail"]


def test_vendors_categories_and_changes(client):
    vendors = client.get("/vendors").json()
    acme = next(v for v in vendors["vendors"] if v["name"] == "Acme AG")
    assert acme["status"] == "not_in_records"
    detail = client.get(f"/vendors/{acme['id']}").json()
    assert detail["invoices"][0]["id"] == "doc-000000000001"
    r = client.post(
        f"/vendors/{acme['id']}/changes",
        json={"field": "category", "value": "Telecom", "by": "Ana"},
    )
    assert r.status_code == 200
    assert (
        client.post(
            f"/vendors/{acme['id']}/changes", json={"field": "secret", "value": "x"}
        ).status_code
        == 422
    )
    names = [c["category"] for c in client.get("/categories").json()["categories"]]
    assert "Telecom" in names
    assert client.get("/invoices/doc-000000000001/zefix").json()["status"] in (
        "not_configured",
        "not_found",
    )
