"""Feedback loop: what the accounts team corrected or noted is used on the supplier's next invoice.

Two logs written by the API (out/):
- corrections.jsonl: a person changed an extracted field ({id, field, before, after, by, at, uid, iban}).
- review_log.jsonl: a person confirmed or overrode a decision, with an optional note.

On the next invoice from the same supplier (found by a printed UID or IBAN, before any LLM call):
1. OCR memory: a value a person corrected that the OCR printed wrongly ("before" appears in the
   OCR text) is replaced by the corrected value in the OCR lines Apertus reads.
2. Prompt examples: the corrections and reviewer notes go into Apertus's prompt as hints.
The model weights never change; every use is written to the audit ("feedback" and notes).
Batch runs (train/test scoring) do not use it, so scores cannot move.
"""

import json
import re
from pathlib import Path

from invoice_triage.normalise.reconcile import ocr_text

MAX_HINTS = 8


def _rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _norm(s: str | None) -> str:
    return re.sub(r"[^0-9A-Z]", "", (s or "").upper())


def page_key_text(prep: dict) -> str:
    """The invoice text without spaces and punctuation, upper case: a supplier's UID or IBAN
    matches it however the OCR spaced it ("IE25KCNO 499271022430 08")."""
    text = ocr_text(prep) + " " + str((prep.get("qr_bill") or {}).get("iban") or "")
    return _norm(text)


class Feedback:
    def __init__(self, out: Path):
        self.corrections = out / "corrections.jsonl"
        self.reviews = out / "review_log.jsonl"

    def record(self, row: dict) -> None:
        self.corrections.parent.mkdir(parents=True, exist_ok=True)
        with self.corrections.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _same_supplier(self, rows: list[dict], page: str) -> list[dict]:
        """Rows whose supplier UID or IBAN is printed on this invoice."""
        return [
            r
            for r in rows
            if any(k and k in page for k in (_norm(r.get("uid")), _norm(r.get("iban"))))
        ]

    def apply(self, prep: dict) -> tuple[dict, str | None, dict]:
        """(prep with OCR memory applied, prompt hint block or None, audit info)."""
        keys = page_key_text(prep)
        info = {"corrections": [], "ocr_fixes": [], "notes": []}
        fixes = [
            r
            for r in self._same_supplier(_rows(self.corrections), keys)
            if r.get("after") not in (None, "") and r.get("id") != prep["id"]
        ][-MAX_HINTS:]
        notes = [
            r
            for r in self._same_supplier(_rows(self.reviews), keys)
            if (r.get("note") or "").strip() and r.get("id") != prep["id"]
        ][-MAX_HINTS:]

        # 1. OCR memory: replace a misread a person corrected, where this page prints it again.
        lines = [list(p) for p in prep["ocr_lines"]]
        for r in fixes:
            before, after = str(r.get("before") or ""), str(r["after"])
            if len(before) < 4 or before == after:
                continue
            hit = False
            for page in lines:
                for i, line in enumerate(page):
                    if before in line:
                        page[i] = line.replace(before, after)
                        hit = True
            if hit:
                info["ocr_fixes"].append(
                    {"field": r.get("field"), "before": before, "after": after}
                )
        if info["ocr_fixes"]:
            prep = {**prep, "ocr_lines": lines}

        # 2. Prompt examples: earlier corrections and reviewer notes for this supplier.
        blocks = [
            f"- {r.get('field')}: the system read "
            f"{json.dumps(r.get('before')) if r.get('before') else 'nothing'}, "
            f'{r.get("by") or "a person"} corrected it to "{r["after"]}"'
            for r in fixes
        ]
        blocks += [
            f'- reviewer note ({r.get("disposition") or "feedback"}): "{r["note"].strip()[:300]}"' for r in notes
        ]
        info["corrections"] = [r.get("id") for r in fixes]
        info["notes"] = [r.get("id") for r in notes]
        if not blocks:
            return prep, None, info
        text = (
            "=== Feedback from the accounts team on earlier invoices of this supplier ===\n"
            "People corrected these readings before. If THIS invoice prints the same thing, read it "
            "the corrected way; every value must still come from THIS invoice's text.\n"
            + "\n".join(blocks)
        )
        return prep, text, info
