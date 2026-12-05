"""Bill categories, the Zefix check and the address book (no network, no model)."""

import json
import sqlite3

from invoice_triage.enrich.address_book import AddressBook, append_change
from invoice_triage.enrich.categories import categorise
from invoice_triage.enrich.zefix import Zefix, name_key


def test_categorise_by_words_in_any_language():
    assert categorise("Stromlieferung 1'200 kWh Netznutzung")["category"] == "Electricity"
    assert categorise("Abonnement fibra ottica")["group"] == "Utilities"
    assert categorise("Deepcleaningofproduction hall")["category"] == "Cleaning and facilities"
    assert categorise("Rue de la Gasse 4")["category"] == "Other"  # "gas" is not a word here
    assert categorise("", "Arnold Revision AG")["source"] == "supplier name"


def test_name_key_ignores_accents_and_legal_form():
    assert name_key("Bugnon Sàrl") == name_key("BUGNON SARL") == "bugnon"


def _zefix(tmp_path, answers):
    z = Zefix(tmp_path / "cache.json", user="u", password="p")
    z._http = lambda method, path, body=None, public=False: answers[path]
    return z


def test_zefix_verified_name_differs_and_found_by_name(tmp_path):
    rec = {
        "name": "Bugnon Sàrl",
        "uid": "CHE626912325",
        "legalSeat": "Lausanne",
        "status": "ACTIVE",
    }
    z = _zefix(tmp_path, {"/company/uid/CHE626912325": [rec], "/company/search": [rec]})
    assert z.check("Bugnon SARL", "CHE-626.912.325")["status"] == "verified"
    assert z.check("Bugnon Frères", "CHE-626.912.325", refresh=True)["status"] == "name_differs"
    found = z.check("Bugnon Sàrl", None)
    assert found["status"] == "found_by_name" and found["match"]["uid"] == "CHE-626.912.325"


def test_zefix_disabled_sends_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("ZEFIX_ENABLED", "false")
    z = Zefix(tmp_path / "cache.json", user="", password="")
    z._http = lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("no network without credentials")
    )
    assert z.check("Acme AG", "CHE-123.456.789")["status"] == "not_configured"


def _data(tmp_path):
    data, out = tmp_path / "data", tmp_path / "out"
    data.mkdir()
    con = sqlite3.connect(data / "elsinore.sqlite")
    con.executescript(
        """CREATE TABLE vendors (vendor_key INTEGER PRIMARY KEY, uid TEXT, name TEXT, iban TEXT,
           street TEXT, house_number TEXT, zip TEXT, city TEXT, country TEXT);
           CREATE TABLE blacklist (name TEXT, uid TEXT, iban TEXT, reason TEXT);
           CREATE TABLE paid_invoices (vendor_key INTEGER, invoice_number TEXT, issued_on TEXT,
           total REAL, currency TEXT, paid_on TEXT);
           INSERT INTO vendors VALUES (1, 'CHE-111.222.333', NULL, NULL, NULL, NULL, '4000', NULL, NULL);
           INSERT INTO vendors VALUES (2, 'CHE-444.555.666', 'Bad Corp AG', NULL, NULL, NULL, NULL, NULL, NULL);
           INSERT INTO blacklist VALUES ('Bad Corp AG', 'CHE-444.555.666', 'CH00', 'fraud');
           INSERT INTO paid_invoices VALUES (1, 'A1', '2025-01-01', 100.0, 'CHF', '2025-01-05');"""
    )
    con.commit()
    con.close()
    audit = out / "train" / "audit"
    audit.mkdir(parents=True)
    ext = {
        "number": "A2",
        "issued_on": "2025-02-01",
        "total": 50.0,
        "currency": "CHF",
        "issuer": {
            "name": "Strom Basel AG",
            "uid": "CHE-111.222.333",
            "address": {"city": "Basel"},
        },
        "payment": {"iban": "CH12"},
    }
    (audit / "doc-1.json").write_text(
        json.dumps(
            {
                "id": "doc-1",
                "disposition": "not_pay",
                "extraction": ext,
                "flags": [{"code": "iban_vendor_mismatch"}],
            }
        ),
        encoding="utf-8",
    )
    return data, out


def test_address_book_fills_from_invoices_and_logs_changes(tmp_path):
    data, out = _data(tmp_path)
    book = AddressBook(data, out, ["train"])
    v = {e["id"]: e for e in book.build()["vendors"]}
    assert v["1"]["name"] == "Strom Basel AG" and v["1"]["sources"]["name"] == "invoice"
    assert v["1"]["city"] == "Basel" and v["1"]["zip"] == "4000"
    assert v["1"]["status"] == "needs_attention" and v["1"]["category"] == "Electricity"
    assert v["2"]["status"] == "blocked"
    append_change(
        out / "vendor_changes.jsonl",
        {"target": "vendor", "id": "1", "field": "iban", "old": None, "new": "CH99", "by": "Ana"},
    )
    e = {x["id"]: x for x in book.build()["vendors"]}["1"]
    assert e["iban"] == "CH99" and e["sources"]["iban"] == "person"
    hist = book.history(e)
    assert hist[0]["kind"] == "edit" and hist[0]["new"] == "CH99"
    assert any(h["kind"] == "paid" for h in hist) and hist[-1]["kind"] == "import"


def test_zefix_public_search_needs_no_login(tmp_path, monkeypatch):
    monkeypatch.delenv("ZEFIX_USER", raising=False)
    monkeypatch.delenv("ZEFIX_PASSWORD", raising=False)
    calls = []

    def http(method, path, body=None, public=False):
        calls.append((path, public))
        return {"list": [{"name": "Bugnon Sàrl", "uid": "CHE626912325", "status": "EXISTIEREND"}]}

    z = Zefix(tmp_path / "cache.json", user="", password="")
    z._http = http
    assert z.check("Bugnon Sarl", "CHE-626.912.325")["status"] == "verified"
    assert calls == [("/firm/search.json", True)]
    assert z.check("Bugnon Sàrl", "CHE-111.222.333", refresh=True)["status"] == "uid_differs"
    monkeypatch.setenv("ZEFIX_ENABLED", "false")
    assert z.check("Another Firm AG", None, refresh=True)["status"] == "not_configured"


def test_customer_vat_reads_labels_and_skips_the_supplier():
    from invoice_triage.enrich.customer import customer_vat

    assert customer_vat("N°TVA client:CHE-030.006.295\nIDE:CHE-626.912.325", "CHE-626.912.325") == {
        "value": "CHE-030.006.295",
        "ours": True,
    }
    text = "VAT NO.:CHE-473.299.268MWST\nYOURVATNO.:CHE-030.006.295MWST"
    assert customer_vat(text, "CHE-473.299.268")["value"] == "CHE-030.006.295 MWST"
    other = customer_vat("N.IVACLIENTE:CHE-116.281.710 IVA\nIVA:CHE-324.068.473", "CHE-324.068.473")
    assert other == {"value": "CHE-116.281.710 IVA", "ours": False}
    assert customer_vat("UID:CHE-005.891.743VAT", "CHE-005.891.743") == {
        "value": None,
        "ours": None,
    }


def test_customer_vat_prefers_labelled_customer_over_unlabelled_elsinore_uid():
    from invoice_triage.enrich.customer import customer_vat

    assert customer_vat("CHE-030.006.295 MWST\nCustomer UID: CHE-116.281.710 IVA") == {
        "value": "CHE-116.281.710 IVA",
        "ours": False,
    }


def _vendor_with_history():
    paid = [
        {
            "invoice_number": f"2025-00{n:02d}",
            "issued_on": f"2025-{m:02d}-01",
            "total": t,
            "currency": "CHF",
            "paid_on": f"2025-{m:02d}-28",
        }
        for n, m, t in [(10, 1, 1850), (11, 2, 2100), (12, 3, 1980), (13, 4, 2240), (14, 5, 2050)]
    ]
    return {"paid": paid, "invoices": [], "iban": "CH9300762011623852957", "ibans_seen": set()}


def test_behaviour_profile_learns_usual_amount_and_rhythm():
    from invoice_triage.enrich.behaviour import profile

    p = profile(_vendor_with_history())
    assert p["median"] == 2050 and p["low"] == 1850 and p["high"] == 2240
    assert 28 <= p["interval_days"] <= 31 and p["pay_days"] == 27


def test_behaviour_signals_flag_unusual_invoices_only():
    from invoice_triage.enrich.behaviour import signals

    e = _vendor_with_history()
    usual = {
        "id": "x",
        "number": "2025-0015",
        "issued_on": "2025-06-01",
        "due_on": "2025-07-01",
        "total": 2000.0,
        "currency": "CHF",
    }
    assert signals(usual, e) == []
    odd = {**usual, "total": 28000.0, "due_on": "2025-05-09", "issued_on": "2025-05-06"}
    codes = {s["code"] for s in signals(odd, e)}
    assert {"amount_high", "urgent", "frequency"} <= codes
    near = {**usual, "number": "2025-0O14", "total": 2050.0, "issued_on": "2025-05-02"}
    assert "near_duplicate" in {s["code"] for s in signals(near, e)}
    assert "urgent" in {s["code"] for s in signals(usual, e, "Bitte SOFORT bezahlen")}


def test_behaviour_flags_split_invoices(monkeypatch):
    from invoice_triage.enrich.behaviour import signals

    monkeypatch.setenv("APPROVAL_LIMIT", "5000")
    e = _vendor_with_history()
    e["invoices"] = [
        {"id": "a", "number": "A1", "issued_on": "2025-06-02", "total": 3000.0, "currency": "CHF"}
    ]
    inv = {
        "id": "b",
        "number": "A2",
        "issued_on": "2025-06-03",
        "due_on": "2025-07-03",
        "total": 2500.0,
        "currency": "CHF",
    }
    assert "split" in {s["code"] for s in signals(inv, e)}
