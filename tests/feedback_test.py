import json

from invoice_triage.learn.feedback import Feedback


def _prep(doc_id: str, lines: list[str]) -> dict:
    return {"id": doc_id, "ocr_lines": [lines], "qr_bill": None}


def test_a_correction_is_used_on_the_same_suppliers_next_invoice(tmp_path):
    fb = Feedback(tmp_path)
    fb.record(
        {
            "id": "up-1",
            "field": "supplier.name",
            "before": "Muster Bau AC",
            "after": "Muster Bau AG",
            "by": "Ana",
            "uid": "CHE-123.456.788",
            "iban": None,
        }
    )
    (tmp_path / "review_log.jsonl").write_text(
        json.dumps(
            {
                "id": "up-1",
                "action": "override",
                "disposition": "pay",
                "note": "Known supplier, UID printed on page 2",
                "uid": "CHE-123.456.788",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    prep, hints, info = fb.apply(_prep("up-2", ["Muster Bau AC", "UID CHE-123.456.788 MWST"]))
    assert prep["ocr_lines"][0][0] == "Muster Bau AG"
    assert info["ocr_fixes"][0]["after"] == "Muster Bau AG"
    assert "corrected it to" in hints and "Known supplier" in hints


def test_other_suppliers_and_the_same_invoice_are_untouched(tmp_path):
    fb = Feedback(tmp_path)
    fb.record(
        {
            "id": "up-1",
            "field": "supplier.name",
            "before": "Abcd",
            "after": "Abce",
            "uid": "CHE-123.456.788",
        }
    )
    p = _prep("up-3", ["Abcd", "UID CHE-999.999.996"])
    assert fb.apply(p) == (p, None, {"corrections": [], "ocr_fixes": [], "notes": []})
    p = _prep("up-1", ["Abcd", "CHE-123.456.788"])
    assert fb.apply(p)[1] is None
