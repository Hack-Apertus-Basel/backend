import json

import pytest
from export_test import audit
from fastapi.testclient import TestClient
from pdfa3_test import source_pdf

from invoice_triage import demo_app
from invoice_triage.api import app as main_api


@pytest.fixture
def client(tmp_path, monkeypatch):
    out, data = tmp_path / "out", tmp_path / "data"
    for split in ("test",):
        (out / split / "audit").mkdir(parents=True)
        (data / split).mkdir(parents=True)
    ok = audit(i="doc-ok")
    bad = audit(i="doc-bad", disp="not_pay", flags=[{"code": "vendor_blacklisted"}])
    for a in (ok, bad):
        (out / "test" / "audit" / f"{a['id']}.json").write_text(json.dumps(a), encoding="utf-8")
        (data / "test" / f"{a['id']}.pdf").write_bytes(source_pdf())
    monkeypatch.setattr(main_api, "OUT", out)
    monkeypatch.setattr(main_api, "DATA", data)
    monkeypatch.setattr(demo_app, "_store", None)
    return TestClient(demo_app.app)


def test_main_routes_still_work_and_list_the_queue(client):
    ids = {r["id"] for r in client.get("/invoices?split=test").json()}
    assert ids == {"doc-ok", "doc-bad"}


def test_invoice_json_and_ledger(client):
    assert client.get("/layers/invoices/doc-ok/invoice.json").json()["invoice_id"] == "doc-ok"
    body = client.get("/layers/ledger.csv").text
    assert "doc-ok" in body and "doc-bad" in body


def test_approval_is_a_human_action_with_hard_blocks(client):
    assert (
        client.post("/layers/invoices/doc-ok/approve", json={"reviewer": "alaa"}).status_code == 200
    )
    assert (
        client.post("/layers/invoices/doc-bad/approve", json={"reviewer": "alaa"}).status_code
        == 409
    )
    assert client.post("/layers/invoices/doc-ok/approve", json={"reviewer": ""}).status_code == 409
    assert (main_api.OUT / "layers_payments.jsonl").read_text(encoding="utf-8").count("\n") == 1


def test_edit_is_stored_and_locked(client):
    r = client.post(
        "/layers/invoices/doc-ok/edits",
        json={"field": "number", "value": "X-9", "reviewer": "alaa"},
    )
    assert r.status_code == 201 and r.json()["locked"] == {"number": "X-9"}
    assert client.get("/layers/invoices/doc-ok/edits").json()["locked"] == {"number": "X-9"}


def test_facturx_pdf_download_or_clear_refusal(client):
    r = client.get("/layers/invoices/doc-ok/facturx.pdf")
    assert r.status_code in (200, 409)
    if r.status_code == 200:
        assert r.content.startswith(b"%PDF")
    assert client.get("/layers/invoices/nope/invoice.json").status_code == 404


def test_corrections_reach_the_invoice_and_cannot_clear_a_hard_block(client, monkeypatch):
    monkeypatch.setattr(demo_app, "_revalidate", lambda ext: ("pay", []))  # the edit "fixes" it
    for i, field, value in (("doc-ok", "number", "X-9"), ("doc-bad", "number", "X-9")):
        r = client.post(
            f"/layers/invoices/{i}/edits", json={"field": field, "value": value, "reviewer": "a"}
        )
        assert r.status_code == 201
    ok = client.get("/layers/invoices/doc-ok/invoice.json").json()
    assert ok["corrections"] == ["number"] and ok["decision"] == "pay"
    assert ok["extraction"]["number"] == "X-9"
    bad = client.get("/layers/invoices/doc-bad/invoice.json").json()
    assert bad["decision"] == "not_pay"  # the blacklist block survives the edit


def test_reconstructed_pdf_uses_the_corrected_values(client, monkeypatch):
    monkeypatch.setattr(demo_app, "_revalidate", lambda ext: ("pay", []))
    client.post(
        "/layers/invoices/doc-ok/edits",
        json={"field": "number", "value": "X-9", "reviewer": "a"},
    )
    r = client.get("/layers/invoices/doc-ok/reconstructed.pdf")
    assert r.status_code in (200, 409)
    if r.status_code == 200:
        import io

        import pypdf

        reader = pypdf.PdfReader(io.BytesIO(r.content))
        assert "X-9" in reader.attachments["factur-x.xml"][0].decode()
    assert client.get("/layers/invoices/nope/reconstructed.pdf").status_code == 404


def test_submission_csv_is_the_kaggle_format_and_ignores_corrections(client):
    import csv
    import io

    client.post(
        "/layers/invoices/doc-ok/edits",
        json={"field": "number", "value": "X-9", "reviewer": "a"},
    )
    r = client.get("/layers/export/submission.csv?split=test")
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert r.text.splitlines()[0] == "id,extraction,disposition"
    assert [x["id"] for x in rows] == ["doc-bad", "doc-ok"]
    ok = next(x for x in rows if x["id"] == "doc-ok")
    assert json.loads(ok["extraction"])["number"] == "N1"  # the scored file never sees the edit
    assert {x["disposition"] for x in rows} == {"pay", "not_pay"}
    assert client.get("/layers/export/submission.csv?split=nope").status_code == 404


def test_ledger_csv_and_xlsx_list_paid_and_refused_with_corrections(client, monkeypatch):
    import csv
    import io

    import openpyxl

    from invoice_triage.export import ledger

    monkeypatch.setattr(demo_app, "_revalidate", lambda ext: ("pay", []))
    client.post(
        "/layers/invoices/doc-ok/edits",
        json={"field": "number", "value": "X-9", "reviewer": "a"},
    )
    rows = list(csv.DictReader(io.StringIO(client.get("/layers/ledger.csv?split=all").text)))
    assert {r["invoice_id"]: r["decision"] for r in rows} == {"doc-bad": "not_pay", "doc-ok": "pay"}
    assert next(r for r in rows if r["invoice_id"] == "doc-ok")["number"] == "X-9"
    x = client.get("/layers/ledger.xlsx?split=all")
    assert x.status_code == 200 and x.headers["content-type"].endswith("spreadsheetml.sheet")
    ws = openpyxl.load_workbook(io.BytesIO(x.content)).active
    assert [c.value for c in ws[1]] == ledger.COLUMNS and ws.max_row == 3
