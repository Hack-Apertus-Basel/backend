"""The supplier address book: Elsinore's vendor records, filled in from the invoices we read.

Plain code over three sources, nothing is guessed:
  1. data/elsinore.sqlite (vendors, blacklist, paid_invoices): the ERP's records.
  2. out/<split>/audit/*.json: what the pipeline read on each invoice.
  3. out/vendor_changes.jsonl: changes people made here (an append-only log, the "change history").

A field missing in the records is filled from the newest invoice that shows it, and marked as such
(source "invoice"), so the clerk can see it is not yet confirmed in the ERP.
"""

import copy
import json
import re
import sqlite3
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

from invoice_triage.enrich.categories import GROUP, NAMES, categorise
from invoice_triage.enrich.zefix import name_key, uid_digits

FIELDS = ("name", "uid", "iban", "street", "house_number", "zip", "city", "country")
EDITABLE = (*FIELDS, "category")


def _uid_key(uid: str | None) -> str | None:
    d = uid_digits(uid)
    return f"CHE{d}" if d else None


def _ocr_text(data: Path, invoice_id: str) -> str:
    p = data / "cache" / "prepare" / f"{invoice_id}.json"
    if not p.exists():
        return ""
    return _ocr_text_file(str(p), p.stat().st_mtime_ns)


@lru_cache(maxsize=4096)
def _ocr_text_file(path: str, _mtime: int) -> str:
    """OCR text of one prepared invoice; cached until the file changes (prepare files are large)."""
    prep = json.loads(Path(path).read_text(encoding="utf-8"))
    lines = prep.get("ocr_lines") or []
    flat = []
    for page in lines:
        flat.extend(page if isinstance(page, list) else [page])
    text = " ".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in flat)
    return text or prep.get("text_layer") or ""


def read_changes(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def append_change(path: Path, change: dict) -> dict:
    change = {"at": datetime.now(UTC).isoformat(), **change}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(change, ensure_ascii=False) + "\n")
    return change


_BUILT: dict[tuple, tuple[tuple, dict]] = {}


class AddressBook:
    def __init__(self, data: Path, out: Path, splits: list[str]):
        self.data, self.out, self.splits = data, out, splits
        self.changes_path = out / "vendor_changes.jsonl"
        self.review_log = out / "review_log.jsonl"

    # ---------- sources ----------
    def _records(self):
        db = self.data / "elsinore.sqlite"
        if not db.exists():
            return [], [], []
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        vendors = [dict(r) for r in con.execute("SELECT * FROM vendors")]
        black = [dict(r) for r in con.execute("SELECT * FROM blacklist")]
        paid = [dict(r) for r in con.execute("SELECT * FROM paid_invoices")]
        con.close()
        return vendors, black, paid

    def _audits(self) -> list[dict]:
        rows = []
        for s in self.splits:
            for p in sorted((self.out / s / "audit").glob("*.json")):
                a = json.loads(p.read_text(encoding="utf-8"))
                a["_split"], a["_mtime"] = s, p.stat().st_mtime
                rows.append(a)
        return rows

    def invoice_category(self, audit: dict, changes: list[dict] | None = None) -> dict:
        if changes is None:
            changes = read_changes(self.changes_path)
        mine = [
            c
            for c in changes
            if c.get("target") == "invoice"
            and c.get("id") == audit["id"]
            and c.get("field") == "category"
        ]
        if mine:
            cat = mine[-1]["new"]
            return {
                "category": cat,
                "group": GROUP.get(cat, "Other"),
                "source": "person",
                "matched": [],
            }
        issuer = (audit.get("extraction") or {}).get("issuer") or {}
        return categorise(_ocr_text(self.data, audit["id"]), issuer.get("name"))

    # ---------- build ----------
    def _signature(self) -> tuple:
        """Changes whenever an input of build() changes, so a cached result stays correct."""
        files = [self.data / "elsinore.sqlite", self.changes_path, self.review_log]
        for s in self.splits:
            files.extend((self.out / s / "audit").glob("*.json"))
        return tuple((str(f), f.stat().st_mtime_ns) for f in files if f.exists())

    def build(self) -> dict:
        """The address book. Reading every audit and OCR file is slow, so the result is reused
        until one of them changes."""
        key = (str(self.data), str(self.out), tuple(self.splits))
        sig = self._signature()
        hit = _BUILT.get(key)
        if hit and hit[0] == sig:
            return copy.deepcopy(hit[1])
        built = self._build()
        _BUILT[key] = (sig, built)
        return copy.deepcopy(built)

    def _build(self) -> dict:
        vendors, black, paid = self._records()
        audits = self._audits()
        changes = read_changes(self.changes_path)
        reviews = [
            r for r in read_changes(self.review_log) if r.get("action") in ("confirm", "override")
        ]

        book: dict[str, dict] = {}
        by_uid: dict[str, str] = {}
        by_name: dict[str, str] = {}
        for v in vendors:
            vid = str(v["vendor_key"])
            e = {
                "id": vid,
                "in_records": True,
                **{f: v.get(f) for f in FIELDS},
                "sources": {f: "records" for f in FIELDS if v.get(f)},
                "invoices": [],
                "paid": [],
            }
            book[vid] = e
            if _uid_key(v["uid"]):
                by_uid[_uid_key(v["uid"])] = vid
            if v.get("name"):
                by_name.setdefault(name_key(v["name"]), vid)

        black_by_uid = {_uid_key(b["uid"]): b for b in black}
        black_by_name = {name_key(b["name"]): b for b in black}

        for a in sorted(audits, key=lambda a: a["_mtime"], reverse=True):
            ext = a.get("extraction") or {}
            iss = ext.get("issuer") or {}
            addr = iss.get("address") or {}
            seen = {
                "name": iss.get("name"),
                "uid": iss.get("uid"),
                "iban": (ext.get("payment") or {}).get("iban"),
                "street": addr.get("street"),
                "house_number": addr.get("house_number"),
                "zip": addr.get("zip"),
                "city": addr.get("city"),
                "country": addr.get("country"),
            }
            vid = by_uid.get(_uid_key(seen["uid"])) or by_name.get(name_key(seen["name"]))
            if vid is None:
                key = (
                    _uid_key(seen["uid"])
                    or re.sub(r"[^a-z0-9]+", "-", name_key(seen["name"]))
                    or a["id"]
                )
                vid = f"inv-{key}"
                if vid not in book:
                    book[vid] = {
                        "id": vid,
                        "in_records": False,
                        **{f: None for f in FIELDS},
                        "sources": {},
                        "invoices": [],
                        "paid": [],
                    }
                if _uid_key(seen["uid"]):
                    by_uid[_uid_key(seen["uid"])] = vid
                if seen["name"]:
                    by_name.setdefault(name_key(seen["name"]), vid)
            e = book[vid]
            for f, val in seen.items():
                if val and not e.get(f):
                    e[f], e["sources"][f] = val, "invoice"
            if seen["iban"]:
                e.setdefault("ibans_seen", set()).add(seen["iban"])
            cat = self.invoice_category(a, changes)
            last_review = next((r for r in reversed(reviews) if r.get("id") == a["id"]), None)
            e["invoices"].append(
                {
                    "id": a["id"],
                    "number": ext.get("number"),
                    "issued_on": ext.get("issued_on"),
                    "total": ext.get("total"),
                    "currency": ext.get("currency"),
                    "disposition": (last_review or {}).get("disposition") or a.get("disposition"),
                    "decided_by": (last_review or {}).get("by") if last_review else "paytime",
                    "flag_codes": [f["code"] for f in a.get("flags") or []],
                    "category": cat["category"],
                    "_mtime": a["_mtime"],
                }
            )

        uid_of = {str(v["vendor_key"]): v["uid"] for v in vendors}
        for p in paid:
            vid = str(p["vendor_key"])
            if vid in book:
                book[vid]["paid"].append(
                    {
                        k: p[k]
                        for k in ("invoice_number", "issued_on", "total", "currency", "paid_on")
                    }
                )

        # People's changes win over records and invoices.
        for c in changes:
            if c.get("target") == "vendor" and c.get("id") in book and c.get("field") in EDITABLE:
                e = book[c["id"]]
                if c["field"] == "category":
                    e["category_override"] = c["new"]
                else:
                    e[c["field"]], e["sources"][c["field"]] = c["new"], "person"

        latest_paid = max((date.fromisoformat(p["paid_on"]) for p in paid), default=date.today())
        since = latest_paid - timedelta(days=365)
        out = []
        for e in book.values():
            b = black_by_uid.get(
                _uid_key(e.get("uid") or uid_of.get(e["id"]))
            ) or black_by_name.get(name_key(e.get("name")))
            e["blocked_reason"] = b["reason"] if b else None
            cats = [i["category"] for i in e["invoices"] if i["category"] != "Other"]
            if e.get("category_override"):
                e["category"], e["category_source"] = e.pop("category_override"), "person"
            elif cats:
                e["category"], e["category_source"] = max(set(cats), key=cats.count), "invoices"
            else:
                guess = categorise("", e.get("name"))
                e["category"], e["category_source"] = (
                    guess["category"],
                    "name" if guess["category"] != "Other" else "none",
                )
            e["group"] = GROUP.get(e["category"], "Other")
            spend: dict[str, float] = defaultdict(float)
            for p in e["paid"]:
                if date.fromisoformat(p["paid_on"]) > since:
                    spend[p["currency"]] += p["total"]
            e["spend_12m"] = {k: round(v, 2) for k, v in spend.items()}
            e["invoice_count"] = len(e["paid"]) + len(e["invoices"])
            dates = [p["paid_on"] for p in e["paid"]] + [
                i["issued_on"] for i in e["invoices"] if i["issued_on"]
            ]
            e["last_activity"] = max(dates) if dates else None
            held = [i for i in e["invoices"] if i["disposition"] != "pay"]
            missing = [f for f in ("name", "uid", "iban") if not e.get(f)]
            e["missing"] = missing
            if e["blocked_reason"]:
                e["status"] = "blocked"
            elif not e["in_records"]:
                e["status"] = "not_in_records"
            elif held:
                e["status"] = "needs_attention"
            else:
                e["status"] = "active"
            e["ibans_seen"] = sorted(e.get("ibans_seen") or [])
            e["display_name"] = e.get("name") or (
                f"Unnamed supplier {e['uid']}" if e.get("uid") else "Unnamed supplier"
            )
            out.append(e)

        groups = defaultdict(list)
        for e in out:
            if e.get("name"):
                groups[name_key(e["name"])].append(e["id"])
        duplicates = [
            {"name": book[ids[0]]["display_name"], "ids": ids}
            for ids in groups.values()
            if len(ids) > 1
        ]

        order = {"blocked": 1, "not_in_records": 0, "needs_attention": 0, "active": 2}
        out.sort(key=lambda e: (order[e["status"]], -e["invoice_count"], e["display_name"].lower()))
        return {
            "vendors": out,
            "duplicates": duplicates,
            "period": {"from": since.isoformat(), "to": latest_paid.isoformat()},
        }

    def summary(self, e: dict) -> dict:
        keep = (
            "id",
            "display_name",
            "name",
            "uid",
            "iban",
            "street",
            "house_number",
            "zip",
            "city",
            "country",
            "in_records",
            "status",
            "blocked_reason",
            "category",
            "group",
            "category_source",
            "spend_12m",
            "invoice_count",
            "last_activity",
            "missing",
            "sources",
        )
        return {k: e.get(k) for k in keep}

    def history(self, e: dict) -> list[dict]:
        """Every change to the supplier and every decision on its invoices, newest first."""
        events = []
        ids = {i["id"]: i for i in e["invoices"]}
        for c in read_changes(self.changes_path):
            if c.get("target") == "vendor" and c.get("id") == e["id"]:
                events.append(
                    {
                        "at": c["at"],
                        "who": c.get("by") or "A reviewer",
                        "kind": "edit",
                        "what": f"changed {c['field'].replace('_', ' ')}",
                        "old": c.get("old"),
                        "new": c.get("new"),
                        "note": c.get("note"),
                    }
                )
            if c.get("target") == "invoice" and c.get("id") in ids:
                events.append(
                    {
                        "at": c["at"],
                        "who": c.get("by") or "A reviewer",
                        "kind": "edit",
                        "what": f"set the category of {ids[c['id']]['number'] or c['id']}",
                        "old": c.get("old"),
                        "new": c.get("new"),
                        "note": c.get("note"),
                    }
                )
        for r in read_changes(self.review_log):
            if r.get("id") in ids:
                number = ids[r["id"]]["number"] or r["id"]
                if r.get("action") == "feedback":
                    what = f"left approval feedback on {number}"
                else:
                    verb = "confirmed" if r.get("action") == "confirm" else "overrode the decision to"
                    what = f"{verb} {'pay' if r.get('disposition') == 'pay' else 'do not pay'} on {number}"
                events.append(
                    {
                        "at": r["at"],
                        "who": r.get("by") or "A reviewer",
                        "kind": "review",
                        "what": what,
                        "note": r.get("note"),
                    }
                )
        for i in e["invoices"]:
            at = datetime.fromtimestamp(i["_mtime"], UTC).isoformat()
            if i["flag_codes"]:
                what = f"held {i['number'] or i['id']}: {', '.join(c.replace('_', ' ') for c in i['flag_codes'])}"
            else:
                what = f"approved {i['number'] or i['id']} for payment, all checks passed"
            events.append({"at": at, "who": "paytime", "kind": "auto", "what": what})
        for p in e["paid"]:
            events.append(
                {
                    "at": p["paid_on"],
                    "who": "Payment run",
                    "kind": "paid",
                    "what": f"paid {p['invoice_number']} ({p['currency']} {p['total']:,.2f})",
                }
            )
        events.sort(key=lambda x: x["at"], reverse=True)
        if e["in_records"]:
            events.append(
                {
                    "at": None,
                    "who": "Import",
                    "kind": "import",
                    "what": "created from the vendor master file",
                }
            )
        return events

    def detail(self, e: dict) -> dict:
        d = self.summary(e)
        d["ibans_seen"] = e["ibans_seen"]
        d["invoices"] = [
            {k: v for k, v in i.items() if not k.startswith("_")} for i in e["invoices"]
        ]
        d["paid"] = sorted(e["paid"], key=lambda p: p["paid_on"], reverse=True)
        d["history"] = self.history(e)
        return d

    def categories(self, book: dict) -> list[dict]:
        rows = {
            n: {
                "category": n,
                "group": GROUP[n],
                "spend_12m": defaultdict(float),
                "invoice_count": 0,
                "vendor_ids": set(),
            }
            for n in NAMES
        }
        since = date.fromisoformat(book["period"]["from"])
        for e in book["vendors"]:
            r = rows[e["category"]]
            for p in e["paid"]:
                if date.fromisoformat(p["paid_on"]) > since:
                    r["spend_12m"][p["currency"]] += p["total"]
                    r["invoice_count"] += 1
                    r["vendor_ids"].add(e["id"])
            for i in e["invoices"]:
                ri = rows[i["category"]]
                ri["invoice_count"] += 1
                ri["vendor_ids"].add(e["id"])
        out = []
        for r in rows.values():
            out.append(
                {
                    "category": r["category"],
                    "group": r["group"],
                    "spend_12m": {k: round(v, 2) for k, v in r["spend_12m"].items()},
                    "invoice_count": r["invoice_count"],
                    "vendor_count": len(r["vendor_ids"]),
                }
            )
        out.sort(key=lambda r: -(r["spend_12m"].get("CHF", 0) + r["spend_12m"].get("EUR", 0)))
        return out
