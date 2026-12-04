import json

from invoice_triage import run, run_multi
from invoice_triage.extract import apertus


def test_extra_readings_reach_the_prompt(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "prepare", lambda pdf: {"id": "d1", "ocr_lines": [["x"]]})
    monkeypatch.setattr(run_multi, "_original_prepare", run.prepare)
    monkeypatch.setattr(run_multi, "_original_prompt", lambda prep: "BASE")
    monkeypatch.setattr(apertus, "build_user_prompt", apertus.build_user_prompt)
    run_multi.install({"glm": {"d1": "GLM TEXT"}, "other": {}})
    prep = run.prepare(tmp_path / "d1.pdf")
    out = apertus.build_user_prompt(prep)
    assert out.startswith("BASE") and "Another reading: glm" in out and "GLM TEXT" in out
    assert "reading: other" not in out  # an engine with no reading for this invoice adds nothing
    json.dumps(prep)
