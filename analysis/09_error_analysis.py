"""DA9: error analysis of a pipeline run on train (fields and decisions).

uv run python -m analysis.09_error_analysis out/train  ->  docs/da/runs/<name>.md
"""

import json
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

from analysis.common import DB, load_train
from invoice_triage.validate.rules import Records, decide
from utils.metric import Scorer
from utils.models import InvoiceExtraction


def main() -> None:
    run = Path(sys.argv[1])
    sub = pd.read_csv(run / "submission.csv")
    flat, exts = load_train()
    truth = dict(zip(flat.id, exts, strict=True))
    label = dict(zip(flat.id, flat.disposition, strict=True))
    rec = Records.load(DB)
    field_err = Counter()
    rows, lines = [], []
    for _, r in sub.iterrows():
        pred = json.loads(r.extraction)
        audit = json.loads((run / "audit" / f"{r.id}.json").read_text(encoding="utf-8"))
        s = Scorer.score_extraction(
            InvoiceExtraction.model_validate(truth[r.id]), InvoiceExtraction.model_validate(pred)
        )
        wrong = [str(f) for f, v in s.field_scores.items() if v < 1]
        field_err.update(wrong)
        gt_disp, gt_rules = decide(truth[r.id], rec)
        cause = ""
        if r.disposition != label[r.id]:
            cause = "wrong extraction" if gt_disp == label[r.id] else "rule gap"
        rows.append(
            (
                r.id,
                label[r.id],
                r.disposition,
                cause,
                wrong,
                [f["rule"] for f in audit["flags"]],
                gt_rules,
            )
        )
    n = len(sub)
    lines.append(f"# Run {run} ({n} invoices)\n")
    lines.append("## Field errors\n\n| field | wrong | rate |\n|---|---|---|")
    lines += [f"| {f} | {c} | {c / n:.0%} |" for f, c in field_err.most_common()]
    lines.append(
        "\n## Decision errors\n\n| id | truth | predicted | cause | wrong fields | rules fired | rules on GT |\n|---|---|---|---|---|---|---|"
    )
    for row in rows:
        if row[3]:
            lines.append("| " + " | ".join(str(x) for x in row) + " |")
    out = Path("docs/da/runs")
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{run.name}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    # Field diffs for debugging
    for rid, *_ in rows[:0]:
        pass


if __name__ == "__main__":
    main()
