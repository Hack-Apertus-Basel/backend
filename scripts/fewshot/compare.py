"""Per-field score of two train runs on the same invoices (e.g. without and with few-shot hints).

    uv run python scripts/fewshot/compare.py out_zero/train/submission.csv out_fs/train/submission.csv

Scores only the invoices both files hold, with the Kaggle scorer of utils/. Prints a Markdown table:
field accuracy for A and B and the difference, then extraction, balanced accuracy and product.
"""

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from utils.constants import ExtractionScoringField
from utils.metric import Scorer, SubmissionReader


def field_scores(pred_csv: str, truth_csv: str, ids: set[str]) -> tuple[dict, object]:
    truth = pd.read_csv(truth_csv, dtype=str, keep_default_na=False)
    pred = pd.read_csv(pred_csv, dtype=str, keep_default_na=False)
    truth, pred = truth[truth.id.isin(ids)], pred[pred.id.isin(ids)]
    gts = {g.id: g for g in SubmissionReader.read_ground_truths(truth)}
    preds = SubmissionReader.read_predictions(pred)
    per_field = {f: 0.0 for f in ExtractionScoringField}
    for p in preds:
        s = Scorer.score_extraction(gts[p.id].extraction, p.extraction)
        for f, v in s.field_scores.items():
            per_field[f] += v / len(preds)
    run = Scorer.run(list(gts.values()), preds, True)
    return per_field, run


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--truth", default="data/train.csv")
    ap.add_argument(
        "--ids", help="optional file with one id per line (e.g. only invoices with hints)"
    )
    args = ap.parse_args()
    ids = set(pd.read_csv(args.a).id) & set(pd.read_csv(args.b).id)
    if args.ids:
        ids &= set(Path(args.ids).read_text(encoding="utf-8").split())
    fa, ra = field_scores(args.a, args.truth, ids)
    fb, rb = field_scores(args.b, args.truth, ids)
    print(f"{len(ids)} invoices\n\n| field | A | B | B - A |\n|---|---|---|---|")
    for f in ExtractionScoringField:
        print(f"| {f.value} | {fa[f]:.4f} | {fb[f]:.4f} | {fb[f] - fa[f]:+.4f} |")
    for name in ("extraction_score", "classification_score", "leaderboard_score"):
        a, b = getattr(ra, name), getattr(rb, name)
        print(f"| **{name}** | {a:.4f} | {b:.4f} | {b - a:+.4f} |")


if __name__ == "__main__":
    main()
