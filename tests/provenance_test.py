"""Tests for extraction provenance — the record the donor's 12 receipts lack."""

import pytest

from invoice_triage.provenance import ExtractionProvenance, attach


def _p(**over):
    base = {"ocr_engine": "tesseract", "ocr_confidence": 0.91, "model_id": "tesseract-5.3.4"}
    base.update(over)
    return ExtractionProvenance(**base)


def test_records_engine_confidence_and_model():
    d = _p().to_dict()
    assert d["ocr_engine"] == "tesseract"
    assert d["ocr_confidence"] == 0.91
    assert d["model_id"] == "tesseract-5.3.4"


def test_confidence_basis_defaults_to_engine_so_it_cannot_read_as_accuracy():
    assert _p().confidence_basis == "engine"


def test_timestamp_is_utc_iso():
    assert _p().extracted_at.endswith("+00:00")


def test_rejects_a_tesseract_0_100_score_that_was_not_normalised():
    with pytest.raises(ValueError, match="0..100"):
        _p(ocr_confidence=91.0)


def test_rejects_negative_confidence():
    with pytest.raises(ValueError):
        _p(ocr_confidence=-0.1)


def test_unattributed_extraction_is_refused():
    with pytest.raises(ValueError, match="ocr_engine is required"):
        _p(ocr_engine="")
    with pytest.raises(ValueError, match="model_id is required"):
        _p(model_id="")


def test_attach_does_not_mutate_the_document():
    doc = {"receipt_id": "coop_2026-07-04"}
    out = attach(doc, _p())
    assert "provenance" not in doc
    assert out["provenance"]["ocr_engine"] == "tesseract"


def test_attach_refuses_to_overwrite_existing_provenance():
    doc = attach({"receipt_id": "x"}, _p(ocr_engine="paddleocr", model_id="paddleocr-2.9.0"))
    with pytest.raises(ValueError, match="refusing to overwrite"):
        attach(doc, _p())


def test_escalation_is_recorded_when_a_tier_was_retried():
    p = _p(ocr_engine="qwen2.5vl:7b", model_id="qwen2.5vl:7b", escalated_from="paddleocr")
    assert p.to_dict()["escalated_from"] == "paddleocr"
