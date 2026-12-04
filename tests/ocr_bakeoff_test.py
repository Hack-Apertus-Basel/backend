import json

from invoice_triage.eval import ocr_bakeoff as B
from invoice_triage.eval.lang import detect_lang

GOLD = {
    "d1": {
        "number": "0001/2025",
        "total": 108.1,
        "issuer": {
            "name": "Müller Söhne AG",
            "address": {"city": "Zürich", "street": "Bahnhofstrasse"},
        },
    },
    "d2": {
        "number": "F-77",
        "total": 50.0,
        "issuer": {"name": "Étoile Sàrl", "address": {"city": "Genève", "street": "Rue du Lac"}},
    },
}


def test_detect_lang():
    assert detect_lang("Rechnung Nr. 5 MWST Betrag zahlbar bis") == "de"
    assert detect_lang("Facture TVA montant payable échéance") == "fr"
    assert detect_lang("Fattura IVA importo scadenza totale") == "it"
    assert detect_lang("Invoice VAT amount due date total") == "en"
    assert detect_lang("") == "unknown"


def test_scores_are_accent_sensitive_and_shared_ids():
    good = {
        "d1": "Rechnung 0001/2025 Müller Söhne AG Zürich Bahnhofstrasse CHF 108.10",
        "d2": "Facture F-77 Étoile Sàrl Genève Rue du Lac 50.00",
    }
    bad = {
        "d1": "Rechnung 0001/2025 Muller Sohne AG Zurich Bahnhofstrasse CHF 108.10",
        "d2": "Facture F-77 Etoile Sarl Geneve Rue du Lac 50.00",
    }
    res = B.score({"good": good, "bad": bad, "partial": {"d1": "x"}}, GOLD)
    assert res["_ids"]["n"] == 1  # only d1 is read by every engine
    r = B.score({"good": good, "bad": bad}, GOLD, {"d1": "phone photo", "d2": "gray scan"})
    assert r["good"]["all"]["issuer.name"] == (2, 2) and r["bad"]["all"]["issuer.name"] == (0, 2)
    assert r["good"]["lang:de"]["issuer.address.city"] == (1, 1) and r["bad"]["lang:fr"][
        "issuer.address.city"
    ] == (0, 1)
    assert "type:phone photo" in r["good"]
    assert "| issuer.name |" in B.report(r)


def test_loaders(tmp_path):
    (tmp_path / "a.json").write_text(
        json.dumps({"pages": [{"text": "T1"}, {"text": "T2"}]}), encoding="utf-8"
    )
    (tmp_path / "b.json").write_text(json.dumps({"pages": [{"raw": "N"}]}), encoding="utf-8")
    (tmp_path / "c.json").write_text(json.dumps({"ocr_lines": [["L1", "L2"]]}), encoding="utf-8")
    assert B.load_engine(tmp_path) == {"a": "T1\nT2", "b": "N", "c": "L1\nL2"}
