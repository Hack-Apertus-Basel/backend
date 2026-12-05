import json

from invoice_triage.extract import lines as L

EXT = {"subtotal": 100.0, "total": 108.1}
REPLY = json.dumps(
    {
        "lines": [
            {
                "code": "A1",
                "description": "Widget",
                "quantity": 2,
                "unit": "Stk",
                "unit_price": 30,
                "vat_rate": 8.1,
                "net_amount": 60,
            },
            {
                "code": None,
                "description": "Work",
                "quantity": "1",
                "unit": "Std.",
                "unit_price": "40.00",
                "vat_rate": 8.1,
                "net_amount": "40.00",
            },
        ]
    }
)


def test_parse_and_reconcile():
    lines = L.parse_lines("```json\n" + REPLY + "\n```")
    assert [ln["unit_code"] for ln in lines] == ["C62", "HUR"] and lines[1]["net_amount"] == 40.0
    assert L.reconcile_lines(lines, EXT)["ok"]


def test_detects_missing_line_gross_and_bad_math():
    lines = L.parse_lines(REPLY)
    assert "net is 100.0" in L.reconcile_lines(lines[:1], EXT)["problems"][0]
    gross = [{**lines[0], "net_amount": 108.1, "unit_price": 54.05}]
    assert "GROSS" in L.reconcile_lines(gross, EXT)["problems"][0]
    bad = [{**lines[0], "net_amount": 61.0}, lines[1]]
    assert L.reconcile_lines(bad, {"subtotal": 101.0, "total": 109.2})["bad_lines"] == ["1"]


def test_tax_bands_net_and_cache(tmp_path, monkeypatch):
    lines = L.parse_lines(REPLY)
    assert L.tax_bands(lines) == [{"rate": 8.1, "net": 100.0, "vat": 8.1}]
    monkeypatch.setattr(L, "CACHE", tmp_path)
    calls = []
    prep = {"id": "d1", "ocr_lines": [["x"]]}
    chat = lambda m, model: calls.append(1) or REPLY
    a = L.extract_lines(prep, EXT, chat)
    b = L.extract_lines(prep, EXT, chat)
    assert a == b and len(calls) == 1 and a["check"]["ok"]
    assert not L.extract_lines(
        {"id": "d2", "ocr_lines": [["y"]]}, EXT, lambda m, model: "not json"
    )["check"]["ok"]
