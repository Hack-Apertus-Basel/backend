"""Same-vendor few-shot hints: where an earlier invoice of the same vendor prints its fields.

Many vendors send several invoices with one layout. Before Apertus reads an invoice, we look for
the vendor in what the invoice itself prints (a CHE UID, an IBAN, the QR-bill creditor IBAN), find
1-2 labelled train invoices of that vendor, and show Apertus the OCR lines in which those invoices
print their number, dates, amounts and reference. The hint is about layout only: the identity
fields (name, UID, IBAN, address) are never shown, because a planted defect (another IBAN, a
misspelled name, a fake UID) must be read as printed, not copied from an older invoice.

Fold safety: on train, an invoice only gets examples from OTHER folds (`fold_of`), never its own
fold and never itself, so a held-out fold score is out-of-sample. On test, every train invoice
can serve as an example. An invoice without a known vendor gets no hint, and its prompt stays
byte-identical to the zero-shot prompt (same cache key, same answer).
"""

import hashlib
import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from invoice_triage.normalise.reconcile import skeleton

FEWSHOT_VERSION = "fs1"  # part of the hint text, so part of the LLM cache key
N_FOLDS = 5
MAX_EXAMPLES = 2
ELSINORE_UID = "CHE-030.006.295"

_UID = re.compile(r"CHE[\s.\-]*(\d{3})[\s.]*(\d{3})[\s.]*(\d{3})", re.IGNORECASE)
_IBAN = re.compile(r"\b((?:CH|LI)\d{2}(?:\s?[0-9A-Z]{4}){4}\s?[0-9A-Z])\b")
_AMOUNT = re.compile(r"\d{1,3}(?:[’'` .,]\d{3})+[.,]\d{2}(?!\d)|\d+[.,]\d{2}(?!\d)")


def fold_of(invoice_id: str, k: int = N_FOLDS) -> int:
    """Fixed fold of an invoice: a hash of its id, so it never depends on file order or a seed."""
    return int(hashlib.sha256(invoice_id.encode()).hexdigest(), 16) % k


def _norm_uid(m: re.Match) -> str:
    return f"CHE-{m.group(1)}.{m.group(2)}.{m.group(3)}"


def _texts(prep: dict) -> list[str]:
    lines = [line for page in prep.get("ocr_lines") or [] for line in page]
    return (
        lines
        + (prep.get("text_layer") or "").splitlines()
        + (prep.get("nv_text") or "").splitlines()
    )


def vendor_keys(prep: dict) -> tuple[list[str], list[str]]:
    """UIDs and IBANs the invoice itself prints (QR-bill IBAN first). Elsinore's UID is left out."""
    text = "\n".join(_texts(prep))
    uids = list(dict.fromkeys(_norm_uid(m) for m in _UID.finditer(text)))
    uids = [u for u in uids if u != ELSINORE_UID]
    ibans = []
    qr = prep.get("qr_bill") or {}
    if qr.get("iban"):
        ibans.append("".join(qr["iban"].split()).upper())
    ibans += ["".join(m.group(1).split()).upper() for m in _IBAN.finditer(text)]
    return uids, list(dict.fromkeys(ibans))


# ---------- where a labelled value is printed ----------


def _parse_amount(token: str) -> float | None:
    t = re.sub(r"[’'` ]", "", token)
    dec = max(t.rfind("."), t.rfind(","))
    if dec < 0:
        return None
    try:
        return float(t[:dec].replace(".", "").replace(",", "") + "." + t[dec + 1 :])
    except ValueError:
        return None


def _date_forms(iso: str) -> list[str]:
    y, m, d = iso.split("-")
    forms = {
        f"{d}.{m}.{y}",
        f"{int(d)}.{int(m)}.{y}",
        f"{d}/{m}/{y}",
        f"{int(d)}/{int(m)}/{y}",
        f"{d}-{m}-{y}",
        iso,
        f"{d}.{m}.{y[2:]}",
    }
    return [f.replace(" ", "") for f in forms]


def _has_letters(line: str) -> bool:
    return sum(c.isalpha() for c in line) >= 3


def _pick(lines: list[str], hit: Callable[[str], bool]) -> str | None:
    """First matching line that also has a label (letters); else the first match at all.

    A bare value ("0037/2025") gets the line above it, which usually holds its label.
    """
    found = [i for i, line in enumerate(lines) if hit(line)]
    labelled = [i for i in found if _has_letters(lines[i])]
    if not found:
        return None
    i = (labelled or found)[0]
    line = lines[i] if labelled or i == 0 else f"{lines[i - 1]} | {lines[i]}"
    return line[:140]


def locate(prep: dict, extraction: dict) -> dict[str, str]:
    """For each layout field of a labelled extraction, the OCR line that prints it."""
    lines = [line.strip() for page in prep.get("ocr_lines") or [] for line in page if line.strip()]
    out: dict[str, str] = {}

    def squash(s: str) -> str:
        return re.sub(r"\s+", "", s)

    number = extraction.get("number")
    if number:
        n = squash(str(number))
        line = _pick(lines, lambda s: n in squash(s))
        if line:
            out["number"] = line
    for key in ("issued_on", "due_on"):
        value = extraction.get(key)
        if value:
            forms = _date_forms(str(value))
            line = _pick(lines, lambda s, forms=forms: any(f in squash(s) for f in forms))
            if line:
                out[key] = line
    for key in ("subtotal", "total"):
        value = extraction.get(key)
        if value is not None:
            target = round(float(value), 2)
            line = _pick(
                lines,
                lambda s, t=target: any(_parse_amount(a) == t for a in _AMOUNT.findall(s)),
            )
            if line:
                out[key] = line
    ref = (extraction.get("payment") or {}).get("reference")
    if ref:
        r = squash(ref)
        line = _pick(lines, lambda s: len(squash(s)) >= 10 and r[:12] in squash(s))
        if line:
            out["reference"] = line
    return out


# ---------- the index of labelled train invoices ----------


@dataclass
class Example:
    id: str
    vendor_name: str
    disposition: str
    extraction: dict


@dataclass
class FewShot:
    """Labelled train invoices, indexed by vendor UID and IBAN, with fold-safe retrieval."""

    examples: dict[str, Example]
    by_uid: dict[str, list[str]]
    by_iban: dict[str, list[str]]
    load_prep: Callable[[str], dict | None]
    split: str = "test"
    k: int = N_FOLDS
    uid_of_iban: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(
        cls,
        data: Path,
        split: str,
        load_prep: Callable[[str], dict | None],
        k: int = N_FOLDS,
    ) -> "FewShot":
        table = pd.read_csv(data / "train.csv")
        examples, by_uid, by_iban = {}, {}, {}
        for row in table.itertuples():
            ext = json.loads(row.extraction)
            issuer = ext.get("issuer") or {}
            examples[row.id] = Example(row.id, issuer.get("name") or "", row.disposition, ext)
            m = _UID.search(issuer.get("uid") or "")
            if m:
                by_uid.setdefault(_norm_uid(m), []).append(row.id)
            iban = (ext.get("payment") or {}).get("iban")
            if iban:
                by_iban.setdefault("".join(iban.split()).upper(), []).append(row.id)
        uid_of_iban = {}
        db = data / "elsinore.sqlite"
        if db.exists():
            con = sqlite3.connect(db)
            for uid, iban in con.execute("SELECT uid, iban FROM vendors WHERE iban IS NOT NULL"):
                if uid and iban:
                    uid_of_iban["".join(iban.split()).upper()] = uid
            con.close()
        return cls(examples, by_uid, by_iban, load_prep, split, k, uid_of_iban)

    def allowed(self, invoice_id: str, example_id: str) -> bool:
        """Never the invoice itself; on train, never an invoice of the same fold."""
        if example_id == invoice_id:
            return False
        if self.split == "train":
            return fold_of(example_id, self.k) != fold_of(invoice_id, self.k)
        return True

    def retrieve(self, prep: dict) -> tuple[list[Example], str | None]:
        """Up to MAX_EXAMPLES same-vendor examples, and the key that matched (uid:/iban:)."""
        uids, ibans = vendor_keys(prep)
        text = skeleton("\n".join(_texts(prep)))
        candidates: list[tuple[str, list[str]]] = [
            (f"uid:{u}", self.by_uid.get(u, [])) for u in uids
        ]
        for iban in ibans:
            ids = list(self.by_iban.get(iban, []))
            if iban in self.uid_of_iban:  # registered IBAN: every invoice of that vendor's UID
                ids += self.by_uid.get(self.uid_of_iban[iban], [])
            candidates.append((f"iban:{iban}", list(dict.fromkeys(ids))))
        for key, ids in candidates:
            ok = [
                self.examples[i]
                for i in sorted(ids)
                if self.allowed(prep["id"], i)
                # same vendor, not a fake reusing its UID: the example's name is printed here too
                and skeleton(self.examples[i].vendor_name)[:12] in text
            ]
            if ok:
                ok.sort(key=lambda e: e.disposition != "pay")  # clean (paid) invoices first
                return ok[:MAX_EXAMPLES], key
        return [], None

    def hints_for(self, prep: dict) -> tuple[str | None, dict]:
        """The hint block for the prompt (None if no usable example) and what the audit records."""
        examples, key = self.retrieve(prep)
        blocks, used = [], []
        for ex in examples:
            ex_prep = self.load_prep(ex.id)
            if not ex_prep:
                continue
            where = locate(ex_prep, ex.extraction)
            if not where:
                continue
            used.append(ex.id)
            body = "\n".join(f'- {f}: printed in the line "{line}"' for f, line in where.items())
            blocks.append(f"Earlier invoice {len(used)} of this vendor:\n{body}")
        info = {
            "version": FEWSHOT_VERSION,
            "vendor_key": key,
            "examples": used,
            "fold": fold_of(prep["id"], self.k) if self.split == "train" else None,
        }
        if not blocks:
            return None, info
        text = (
            f"=== Layout hints ({FEWSHOT_VERSION}): where earlier invoices of the same vendor print "
            "their fields ===\nThese lines come from OTHER invoices. Use them only to find the matching "
            "label and position on THIS invoice; every value must come from THIS invoice's text above "
            "(numbers, dates and amounts differ per invoice; null when this invoice does not print it).\n"
            + "\n\n".join(blocks)
        )
        return text, info
