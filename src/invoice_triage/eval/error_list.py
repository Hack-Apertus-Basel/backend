"""Error list on train: every wrong field and every wrong decision, with the rule flags behind it.

Scores with the official comparison (utils.metric.Scorer), per invoice and per field, and splits the
leaderboard points lost between reading (extraction) and deciding (classification).

    uv run python -m invoice_triage.eval.error_list --pred out/train/submission.csv \
        --audit out/train/audit --out out/train/errors.csv [--fold 0] [--compare other.csv]

Every number here is on train: optimistic in absolute terms (reconcile was tuned on train), fair when
two runs are compared on the same invoices.
"""

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd
import pypdfium2 as pdfium

from invoice_triage.eval.folds import assign_folds
from utils.constants import FIELD_WEIGHTS
from utils.metric import Scorer, SubmissionReader

TOTAL_WEIGHT = sum(FIELD_WEIGHTS.values())  # 26


def doc_kind(pdf: Path) -> str:
    """digital | photo | scan (same rule as scripts/ocr_models/kind.py)."""
    page = pdfium.PdfDocument(str(pdf))[0]
    w, h = page.get_size()
    if len(page.get_textpage().get_text_range().strip()) > 50:
        return "digital"
    return "photo" if h / w < 1.38 else "scan"


def _value(extraction, field: str):
    obj = extraction
    for part in field.split("."):
        obj = getattr(obj, part, None) if obj is not None else None
    if hasattr(obj, "model_dump"):
        return json.dumps(obj.model_dump(), ensure_ascii=False)
    return obj


def _read(path: str) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pred", required=True)
    ap.add_argument("--gold", default="data/train.csv")
    ap.add_argument("--audit", default=None, help="out/<split>/audit, for the rule flags")
    ap.add_argument("--out", default=None, help="CSV of every error (default: next to --pred)")
    ap.add_argument(
        "--fold", type=int, default=None, help="score only this held-out fold (k=5, seed 0)"
    )
    ap.add_argument(
        "--compare", default=None, help="a second predictions file: list where they differ"
    )
    a = ap.parse_args()

    gold_table = _read(a.gold)
    truths = {t.id: t for t in SubmissionReader.read_ground_truths(gold_table)}
    preds = {p.id: p for p in SubmissionReader.read_predictions(_read(a.pred))}
    folds = assign_folds(dict(zip(gold_table["id"], gold_table["disposition"])))
    ids = sorted(i for i in preds if i in truths and (a.fold is None or folds[i] == a.fold))
    run = Scorer.run([truths[i] for i in ids], [preds[i] for i in ids], only_submitted=True)
    E, C = run.extraction_score, run.classification_score

    audit = {}
    if a.audit:
        for i in ids:
            p = Path(a.audit) / f"{i}.json"
            if p.exists():
                audit[i] = json.loads(p.read_text(encoding="utf-8"))

    rows, field_loss, field_wrong = [], Counter(), Counter()
    kind_loss, kinds = defaultdict(float), Counter()
    fp, fn = [], []
    for i in ids:
        t, p = truths[i], preds[i]
        kind = (
            doc_kind(Path("data/train") / f"{i}.pdf")
            if (Path("data/train") / f"{i}.pdf").exists()
            else "?"
        )
        kinds[kind] += 1
        flags = [f.get("rule") or f.get("code") for f in audit.get(i, {}).get("flags", [])]
        sc = Scorer.score_extraction(t.extraction, p.extraction)
        for field, s in sc.field_scores.items():
            if s < 1:
                loss = FIELD_WEIGHTS[field] * (1 - s) / TOTAL_WEIGHT
                field_loss[field.value] += loss
                field_wrong[field.value] += 1
                kind_loss[kind] += loss
                rows.append(
                    {
                        "id": i,
                        "fold": folds[i],
                        "kind": kind,
                        "type": "field",
                        "field": field.value,
                        "score": round(s, 3),
                        "loss": round(loss, 4),
                        "gold": _value(t.extraction, field.value),
                        "pred": _value(p.extraction, field.value) if p.extraction else None,
                        "gold_disposition": t.disposition.value,
                        "pred_disposition": p.disposition.value,
                        "flags": " ".join(map(str, flags)),
                        "reason": audit.get(i, {}).get("reason", ""),
                    }
                )
        if t.disposition != p.disposition:
            (fp if p.disposition.value == "pay" else fn).append(i)
            rows.append(
                {
                    "id": i,
                    "fold": folds[i],
                    "kind": kind,
                    "type": "decision",
                    "field": "disposition",
                    "score": 0,
                    "loss": "",
                    "gold": t.disposition.value,
                    "pred": p.disposition.value,
                    "gold_disposition": t.disposition.value,
                    "pred_disposition": p.disposition.value,
                    "flags": " ".join(map(str, flags)),
                    "reason": audit.get(i, {}).get("reason", ""),
                }
            )

    out = Path(a.out or Path(a.pred).with_name("errors.csv"))
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["id"])
        w.writeheader()
        w.writerows(rows)

    n = len(ids)
    n_pay = sum(truths[i].disposition.value == "pay" for i in ids)
    print(
        f"invoices {n} (fold {a.fold if a.fold is not None else 'all'}) | pay {n_pay} not_pay {n - n_pay} | kinds {dict(kinds)}"
    )
    print(f"extraction {E:.4f} x classification {C:.4f} = leaderboard {E * C:.4f}")
    print(f"points lost: reading {(1 - E) * C:.4f} | deciding {E * (1 - C):.4f}")
    print(
        f"wrong decisions: paid but should refuse {len(fp)} {fp} | refused but should pay {len(fn)} {fn}"
    )
    print("extraction loss by field (share of leaderboard, wrong count):")
    for f, l in field_loss.most_common():
        print(f"  {f:18} {C * l / n:.4f}  ({field_wrong[f]} wrong)")
    print(
        "extraction loss by document kind:", {k: round(C * v / n, 4) for k, v in kind_loss.items()}
    )
    rule_on_fn = Counter(
        r
        for i in fn
        for r in [f.get("rule") or f.get("code") for f in audit.get(i, {}).get("flags", [])]
    )
    if rule_on_fn:
        print("rules that refused invoices that should be paid:", dict(rule_on_fn))
    print("wrote", out, f"({len(rows)} rows)")

    if a.compare:
        other = {p.id: p for p in SubmissionReader.read_predictions(_read(a.compare))}
        diff = [
            i
            for i in ids
            if i in other
            and (
                other[i].disposition != preds[i].disposition
                or Scorer.score_extraction(truths[i].extraction, other[i].extraction).weighted_mean
                != Scorer.score_extraction(truths[i].extraction, preds[i].extraction).weighted_mean
            )
        ]
        better = sum(
            Scorer.score_extraction(truths[i].extraction, other[i].extraction).weighted_mean
            > Scorer.score_extraction(truths[i].extraction, preds[i].extraction).weighted_mean
            for i in diff
        )
        o = Scorer.run(
            [truths[i] for i in ids], [other[i] for i in ids if i in other], only_submitted=True
        )
        print(
            f"compare {a.compare}: leaderboard {o.leaderboard_score:.4f} vs {E * C:.4f} | "
            f"{len(diff)} invoices differ, other reads better on {better}"
        )


if __name__ == "__main__":
    main()
