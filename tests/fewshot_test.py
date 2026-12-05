"""Same-vendor few-shot hints (src/invoice_triage/extract/fewshot.py): fold safety and layout lines."""

import json
import sqlite3

import pandas as pd
import pytest

from invoice_triage.extract import apertus
from invoice_triage.extract.fewshot import (
    FEWSHOT_VERSION,
    N_FOLDS,
    FewShot,
    fold_of,
    locate,
    vendor_keys,
)

UID = "CHE-114.578.123"
IBAN = "CH9300762011623852957"


def _ext(number, total, uid=UID, name="Muster Druck AG", iban=IBAN):
    return {
        "number": number,
        "issued_on": "2025-03-01",
        "due_on": "2025-03-31",
        "currency": "CHF",
        "issuer": {
            "name": name,
            "address": {
                "street": "Hauptstrasse",
                "house_number": "1",
                "zip": "4051",
                "city": "Basel",
                "country": "CH",
            },
            "uid": uid,
        },
        "subtotal": 1000.0,
        "total": total,
        "payment": {"iban": iban, "reference": None},
    }


def _prep(doc_id, number="R-0001", total="1'081.00", name="Muster Druck AG", uid=UID):
    return {
        "id": doc_id,
        "ocr_lines": [
            [
                name,
                f"UID {uid} MWST",
                f"Rechnung Nr. {number}",
                "Basel, 01.03.2025",
                "Zahlbar bis 31.03.2025",
                "Zwischentotal CHF 1'000.00",
                f"Total CHF {total}",
                f"IBAN {IBAN[:4]} {IBAN[4:8]} {IBAN[8:12]} {IBAN[12:16]} {IBAN[16:20]} {IBAN[20:]}",
            ]
        ],
        "text_layer": "",
        "qr_bill": None,
    }


def _ids_in_folds(n_per_fold=3):
    """Train ids of the same vendor spread over every fold."""
    ids, i = {f: [] for f in range(N_FOLDS)}, 0
    while min(len(v) for v in ids.values()) < n_per_fold:
        doc = f"doc-{i:012x}"
        if len(ids[fold_of(doc)]) < n_per_fold:
            ids[fold_of(doc)].append(doc)
        i += 1
    return [d for v in ids.values() for d in v]


@pytest.fixture
def data(tmp_path):
    ids = _ids_in_folds()
    rows = [
        {"id": d, "extraction": json.dumps(_ext(f"R-{k:04d}", 1081.0)), "disposition": "pay"}
        for k, d in enumerate(ids)
    ]
    # a different vendor with its own UID
    rows.append(
        {
            "id": "doc-other0000001",
            "extraction": json.dumps(
                _ext(
                    "X-1",
                    50.0,
                    uid="CHE-999.999.999",
                    name="Other GmbH",
                    iban="CH5604835012345678009",
                )
            ),
            "disposition": "pay",
        }
    )
    pd.DataFrame(rows).to_csv(tmp_path / "train.csv", index=False)
    con = sqlite3.connect(tmp_path / "elsinore.sqlite")
    con.execute("CREATE TABLE vendors (uid TEXT, name TEXT, iban TEXT)")
    con.execute("INSERT INTO vendors VALUES (?, ?, ?)", (UID, "Muster Druck AG", IBAN))
    con.commit()
    con.close()
    preps = {r["id"]: _prep(r["id"], json.loads(r["extraction"])["number"]) for r in rows}
    return tmp_path, ids, preps


def test_fold_is_stable_and_in_range():
    assert fold_of("doc-00429da844c7") == fold_of("doc-00429da844c7")
    assert {fold_of(f"doc-{i}") for i in range(200)} == set(range(N_FOLDS))


def test_vendor_keys_from_printed_text_without_elsinore():
    prep = _prep("doc-x")
    prep["ocr_lines"][0].append("Elsinore Research AG CHE-030.006.295")
    uids, ibans = vendor_keys(prep)
    assert uids == [UID]
    assert ibans == [IBAN]


def test_train_retrieval_never_uses_own_fold_or_itself(data):
    """No leakage: for every train invoice, every example comes from another fold."""
    path, ids, preps = data
    fs = FewShot.load(path, "train", preps.get)
    for doc in ids:
        examples, key = fs.retrieve(preps[doc])
        assert examples, doc
        assert key == f"uid:{UID}"
        for ex in examples:
            assert ex.id != doc
            assert fold_of(ex.id) != fold_of(doc)
        text, info = fs.hints_for(preps[doc])
        assert info["fold"] == fold_of(doc)
        assert all(fold_of(e) != fold_of(doc) for e in info["examples"])
        # the hint never carries the answer of the invoice itself
        assert preps[doc]["ocr_lines"][0][2] not in text


def test_test_split_may_use_every_train_invoice(data):
    path, _, preps = data
    fs = FewShot.load(path, "test", preps.get)
    examples, _ = fs.retrieve(_prep("doc-test00000001", number="R-9999"))
    assert len(examples) == 2


def test_unseen_vendor_gets_no_hint(data):
    path, _, preps = data
    fs = FewShot.load(path, "test", preps.get)
    prep = _prep("doc-new", name="Neue Firma GmbH", uid="CHE-222.333.444")
    prep["ocr_lines"][0] = [line for line in prep["ocr_lines"][0] if not line.startswith("IBAN")]
    text, info = fs.hints_for(prep)
    assert text is None
    assert info["examples"] == [] and info["vendor_key"] is None


def test_fake_reusing_a_uid_under_another_name_gets_no_hint(data):
    path, _, preps = data
    fs = FewShot.load(path, "test", preps.get)
    prep = _prep("doc-fake", name="Totally Different SA")
    prep["ocr_lines"][0] = [line for line in prep["ocr_lines"][0] if not line.startswith("IBAN")]
    assert fs.hints_for(prep)[0] is None


def test_iban_of_registered_vendor_finds_examples_without_uid(data):
    path, _, preps = data
    fs = FewShot.load(path, "test", preps.get)
    prep = _prep("doc-nouid")
    prep["ocr_lines"][0] = [line for line in prep["ocr_lines"][0] if "UID" not in line]
    examples, key = fs.retrieve(prep)
    assert examples and key == f"iban:{IBAN}"


def test_locate_lines_and_no_identity_fields():
    where = locate(_prep("doc-a", number="R-0007"), _ext("R-0007", 1081.0))
    assert where["number"] == "Rechnung Nr. R-0007"
    assert where["issued_on"] == "Basel, 01.03.2025"
    assert where["due_on"] == "Zahlbar bis 31.03.2025"
    assert where["subtotal"] == "Zwischentotal CHF 1'000.00"
    assert where["total"] == "Total CHF 1'081.00"
    assert not {"iban", "uid", "name", "issuer"} & set(where)


def test_hint_block_names_version_and_examples(data):
    path, _, preps = data
    fs = FewShot.load(path, "test", preps.get)
    text, info = fs.hints_for(_prep("doc-test00000001", number="R-9999"))
    assert FEWSHOT_VERSION in text and "OTHER invoices" in text
    assert len(info["examples"]) == 2 and "Total CHF 1'081.00" in text


def test_extract_without_hints_keeps_zero_shot_prompt(monkeypatch, tmp_path):
    """No hint: same prompt, same cache key as before, so unseen vendors do not change."""
    monkeypatch.setattr(apertus, "CACHE", tmp_path)
    seen = []

    def fake_chat(messages, model):
        seen.append(messages[-1]["content"])
        return json.dumps({"number": "R-1"})

    monkeypatch.setattr(apertus, "_chat", fake_chat)
    prep = _prep("doc-k")
    _, meta0 = apertus.extract(prep, "m")
    _, meta1 = apertus.extract(prep, "m", hints="=== Layout hints (fs1) ===\n- number: x")
    assert seen[0] == apertus.build_user_prompt(prep)
    assert seen[1].endswith("- number: x")
    assert meta0["prompt_version"] == apertus.PROMPT_VERSION
    assert meta1["prompt_version"] == f"{apertus.PROMPT_VERSION}+{FEWSHOT_VERSION}"
    assert len(list(tmp_path.iterdir())) == 2  # two cache entries: hints change the key
