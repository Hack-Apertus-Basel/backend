# ruff: noqa: SIM115
"""Grounding of an extractor's answers against the readings it was given (held-out 8B vs 70B check).

    uv run python -m invoice_triage.eval.grounding --pred out_8b/train/submission.csv [--ids-file out/fold0_ids.txt]

Two numbers, per field and overall, on the same text the model saw (build_user_prompt: RapidOCR, text layer,
Nemotron, QR payload):
  grounded      share of the model's non-null values that appear in the readings (eval/printed.py).
                A value not found may be an OCR miss, so this is a not-found rate, not proof of invention.
  null_printed  invoices where the model said null although the correct value IS visible in the readings.
                That is the costly error: null on iban/total/number/uid makes the invoice not_pay.
"""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from invoice_triage.eval.printed import FIELDS, is_printed
from invoice_triage.extract.apertus import build_user_prompt
from invoice_triage.ingest.prepare import nemotron_text, prepare


def _get(d, path):
    for part in path.split("."):
        d = d.get(part) if isinstance(d, dict) else None
    return d


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pred", required=True)
    ap.add_argument("--gold", default="data/train.csv")
    ap.add_argument("--ids-file", default=None)
    a = ap.parse_args()
    gold = {
        r["id"]: json.loads(r["extraction"]) for r in csv.DictReader(open(a.gold, encoding="utf-8"))
    }
    pred = {
        r["id"]: json.loads(r["extraction"] or "{}")
        for r in csv.DictReader(open(a.pred, encoding="utf-8"))
    }
    ids = sorted(pred)
    if a.ids_file:
        keep = set(Path(a.ids_file).read_text(encoding="utf-8").split())
        ids = [i for i in ids if i in keep]
    filled, found, null_printed, examples = Counter(), Counter(), Counter(), []
    for i in ids:
        text = build_user_prompt(
            {**prepare(Path("data/train") / f"{i}.pdf"), "nv_text": nemotron_text(i)}
        )
        for f in FIELDS:
            v = _get(pred[i], f)
            p = is_printed(f, v, text)
            if p is not None:
                filled[f] += 1
                found[f] += bool(p)
            g = _get(gold.get(i, {}), f)
            if v in (None, "") and g not in (None, "") and is_printed(f, g, text):
                null_printed[f] += 1
                examples.append((i, f, g))
    print(
        f"invoices {len(ids)} | grounded {sum(found.values())}/{sum(filled.values())} = "
        f"{sum(found.values()) / max(1, sum(filled.values())):.3f} | null although printed: {sum(null_printed.values())}"
    )
    for f in FIELDS:
        if filled[f] or null_printed[f]:
            print(f"  {f:18} grounded {found[f]:3}/{filled[f]:<3} null_printed {null_printed[f]}")
    for i, f, g in examples[:15]:
        print("  null although printed:", i, f, g)


if __name__ == "__main__":
    main()
