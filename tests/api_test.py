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
        )
    )
    monkeypatch.setattr(api, "OUT", tmp_path / "out")
    monkeypatch.setattr(api, "DATA", tmp_path / "data")
    monkeypatch.setattr(api, "SPLITS", ["test"])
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
    assert "called vendor" in (tmp_path / "out" / "review.jsonl").read_text()
    bad = client.post(
        "/invoices/doc-000000000001/review", json={"action": "x", "disposition": "pay"}
    )
    assert bad.status_code == 422
