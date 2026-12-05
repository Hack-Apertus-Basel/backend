import ast
from pathlib import Path

import pytest

from invoice_triage.local import wrapper
from invoice_triage.local.config import backend
from invoice_triage.local.store import CorrectionStore

SRC = Path("src/invoice_triage")


@pytest.fixture
def store(tmp_path):
    return CorrectionStore(tmp_path / "c.sqlite")


def stages(**kw):
    base = {
        "readers": {"ocr": lambda pages: "text"},
        "extract": lambda prep, b: {"number": "A1", "total": 100.0, "issuer": {"name": "Acme AG"}},
        "decide": lambda ext: ("pay", []),
    }
    return wrapper.Stages(**{**base, **kw})


def test_local_backends_use_one_vote_and_gateway_three():
    assert backend("gateway").votes == 3
    assert backend("cuda").votes == 1 and backend("mac").votes == 1
    assert backend("mac").staged and not backend("cuda").staged
    with pytest.raises(ValueError):
        backend("nope")


def test_edit_is_locked_and_survives_a_rerun(store):
    store.record_edit("doc-1", "issuer.name", "Acme", "Acme AG", reviewer="alaa")
    ext = {"number": "A1", "issuer": {"name": "Acme"}}
    out, locked = store.apply_locks("doc-1", ext)
    assert out["issuer"]["name"] == "Acme AG" and locked == ["issuer.name"]
    assert ext["issuer"]["name"] == "Acme"  # the input is not mutated
    res = wrapper.run(
        "doc-1",
        [],
        stages(extract=lambda p, b: {"issuer": {"name": "Acme"}}),
        backend("cuda"),
        store,
    )
    assert res["extraction"]["issuer"]["name"] == "Acme AG" and res["locked_fields"] == [
        "issuer.name"
    ]


def test_latest_edit_wins(store):
    store.record_edit("doc-1", "total", 1, 2, reviewer="a")
    store.record_edit("doc-1", "total", 2, 3, reviewer="b")
    assert store.locked_fields("doc-1") == {"total": 3}


def test_only_approved_edits_become_training_material(store):
    a = store.record_edit(
        "doc-1", "total", 1, 2, reviewer="a", prompt_version="a1-v5", model_revision="r1"
    )
    b = store.record_edit("doc-2", "total", 1, 2, reviewer="a")
    store.record_edit("doc-3", "total", 1, 2, reviewer="a")
    store.set_status(a, "approved")
    store.set_status(b, "approved")
    rows = store.training_candidates(exclude_invoices={"doc-2"})
    assert [r["invoice_id"] for r in rows] == ["doc-1"]
    assert rows[0]["prompt_version"] == "a1-v5" and rows[0]["model_revision"] == "r1"


def test_guard_holds_but_never_approves():
    held = wrapper.run("d", [], stages(guard=lambda t: 0.95), backend("cuda"))
    assert (
        held["disposition"] == "not_pay"
        and held["flags"][0]["code"] == "prompt_injection_suspected"
    )
    refused = wrapper.run(
        "d", [], stages(guard=lambda t: 0.0, decide=lambda e: ("not_pay", ["R4"])), backend("cuda")
    )
    assert refused["disposition"] == "not_pay" and refused["flags"] == []


def test_staged_backend_releases_each_reader():
    released = []
    st = stages(
        readers={"a": lambda p: "x", "b": lambda p: "y"}, release=lambda name: released.append(name)
    )
    wrapper.run("d", [], st, backend("mac"))
    assert released == ["a", "b"]
    released.clear()
    wrapper.run("d", [], st, backend("cuda"))
    assert released == []


def test_scoring_path_never_imports_the_correction_store():
    """The leaderboard file must not read human edits: no scoring or submission module imports local/."""
    offenders = []
    for path in SRC.rglob("*.py"):
        if "local" in path.parts or path.name == "demo_app.py":  # the demo server may use the store
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else []
            )
            if any(
                n.startswith(("invoice_triage.local", "invoice_triage.demo_app")) for n in names
            ):
                offenders.append(str(path))
    assert offenders == []


def test_injection_classifier_never_reaches_the_submission():
    """The prompt-injection classifier is a review flag in local/ only: no other module names the model,
    reads its scores (ocr/guard/...) or uses the hold threshold, so submission.csv is the same with it on or off."""
    offenders = []
    for path in SRC.rglob("*.py"):
        if "local" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        for needle in (
            "deberta-v3-base-prompt-injection",
            "ocr/guard",
            "GUARD_HOLD",
            "guard_score",
        ):
            if needle in text:
                offenders.append(f"{path}: {needle}")
    assert offenders == []
