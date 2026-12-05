"""One command from PDFs to submission.csv and one audit JSON per invoice.

  uv run python -m invoice_triage.run --split test            # -> out/test/submission.csv
  uv run python -m invoice_triage.run --split train --limit 50

Stages: ingest (render, text layer) -> qr -> ocr -> extract (Apertus) -> reconcile -> rules -> explain.
Every stage is cached under data/cache/, so a rerun with the same inputs gives the same file.
"""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from invoice_triage.decide.explain import explain
from invoice_triage.extract.apertus import extract_vote
from invoice_triage.extract.fewshot import N_FOLDS, FewShot, fold_of
from invoice_triage.ingest.prepare import NEMOTRON, nemotron_text, prepare
from invoice_triage.normalise.known import known_spellings
from invoice_triage.normalise.reconcile import reconcile
from invoice_triage.validate.rules import Records, decide

DATA = Path("data")
VOTES = 3  # Apertus readings per invoice, combined field by field


def _train_prep(doc_id: str) -> dict | None:
    """Prepared OCR of a train invoice, for few-shot hints (prepares it if not cached yet)."""
    pdf = DATA / "train" / f"{doc_id}.pdf"
    return prepare(pdf) if pdf.exists() else None


def process(
    pdf: Path,
    rec: Records,
    model: str | None,
    include_train: bool = True,
    nvidia: bool = False,
    fewshot: FewShot | None = None,
    feedback=None,
) -> dict:
    prep = prepare(pdf)
    fb_hints, fb_info = None, None
    if feedback is not None:  # the accounts team's corrections and notes (learn/feedback.py)
        prep, fb_hints, fb_info = feedback.apply(prep)
    if nvidia:  # second reader: NVIDIA Nemotron Parse output from scripts/nemotron (if present)
        prep = {**prep, "nv_text": nemotron_text(prep["id"])}
    hints, fewshot_info = fewshot.hints_for(prep) if fewshot else (None, None)
    if fb_hints:
        hints = f"{hints}\n\n{fb_hints}" if hints else fb_hints
    raw, meta = extract_vote(prep, model, n=VOTES, hints=hints)
    ext, notes = reconcile(
        raw,
        prep,
        known_spellings(include_train=include_train),
        {u: v.get("iban") for u, v in rec.vendors.items()},
    )
    for f in (fb_info or {}).get("ocr_fixes", []):
        notes.append(
            f"learned: OCR read '{f['before']}' for {f['field']}; a person corrected it to "
            f"'{f['after']}' on an earlier invoice, so the corrected text was used"
        )
    if fb_hints:
        n = len(fb_info["corrections"]) + len(fb_info["notes"])
        notes.append(
            f"learned: {n} earlier correction(s) or note(s) for this supplier given to Apertus"
        )
    disposition, rules = decide(ext, rec)
    flags = explain(rules, ext, rec)
    scored = {k: v for k, v in ext.items() if not k.startswith("_")}
    return {
        "id": pdf.stem,
        "disposition": disposition,
        "extraction": scored,
        "checks_extra": ext.get("_checks") or {},
        "flags": flags,
        "reason": "No rule failed: safe to pay."
        if not flags
        else " ".join(f["message"] for f in flags),
        "notes": notes,
        "qr_bill": prep.get("qr_bill"),
        "n_pages": prep["n_pages"],
        "models": [
            {"name": meta["model"], "role": "extraction", "prompt": meta["prompt_version"]},
            {"name": "RapidOCR PP-OCRv4 (onnxruntime)", "role": "ocr"},
            {"name": "zxing-cpp", "role": "qr"},
        ]
        + (
            [{"name": "NVIDIA Nemotron Parse 2.0", "role": "second reading"}]
            if prep.get("nv_text")
            else []
        ),
        "extract_error": meta.get("error"),
        "fewshot": fewshot_info,
        "feedback": fb_info,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test", choices=["train", "test"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--ids", nargs="*")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--model", default=None)
    ap.add_argument("--out", default="out")
    ap.add_argument(
        "--nvidia", action="store_true", help="also give Apertus the Nemotron Parse text"
    )
    ap.add_argument(
        "--fewshot",
        action="store_true",
        help="add layout hints from same-vendor train invoices (on train: other folds only)",
    )
    ap.add_argument(
        "--fold",
        type=int,
        default=None,
        help=f"train only: run just this held-out fold (0-{N_FOLDS - 1}, hash of the id)",
    )
    args = ap.parse_args()
    if args.nvidia and not any(NEMOTRON.glob(f"{args.split}/*.json")):
        print(
            f"WARNING: --nvidia but no NVIDIA readings in {NEMOTRON}/{args.split}/; running without them. "
            "Fetch them with: python -m uv run scripts/nemotron/launch.py --download"
        )

    rec = Records.load(DATA / "elsinore.sqlite")
    pdfs = sorted((DATA / args.split).glob("*.pdf"))
    if args.ids:
        pdfs = [p for p in pdfs if p.stem in set(args.ids)]
    if args.fold is not None:
        pdfs = [p for p in pdfs if fold_of(p.stem) == args.fold]
    if args.limit:
        pdfs = pdfs[: args.limit]
    fewshot = FewShot.load(DATA, args.split, _train_prep) if args.fewshot else None
    out = Path(args.out) / args.split
    (out / "audit").mkdir(parents=True, exist_ok=True)

    results = []
    with ThreadPoolExecutor(args.workers) as pool:
        futures = {
            pool.submit(process, p, rec, args.model, args.split != "train", args.nvidia, fewshot): p
            for p in pdfs
        }
        for i, fut in enumerate(futures, 1):
            p = futures[fut]
            try:
                r = fut.result()
            except Exception as exc:  # noqa: BLE001  never drop an invoice: hold it for a human
                r = {
                    "id": p.stem,
                    "disposition": "not_pay",
                    "extraction": {},
                    "flags": [
                        {
                            "code": "pipeline_error",
                            "rule": None,
                            "severity": "review",
                            "message": f"Could not process: {exc}",
                            "fix": "Review by hand.",
                        }
                    ],
                }
            (out / "audit" / f"{r['id']}.json").write_text(
                json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            results.append(r)
            if i % 20 == 0:
                print(f"{i}/{len(pdfs)}", flush=True)

    sub = pd.DataFrame(
        {
            "id": r["id"],
            "extraction": json.dumps(r["extraction"], ensure_ascii=False),
            "disposition": r["disposition"],
        }
        for r in sorted(results, key=lambda r: r["id"])
    )
    sub.to_csv(out / "submission.csv", index=False)
    print(
        f"wrote {out / 'submission.csv'}: {len(sub)} rows, "
        f"not_pay rate {(sub.disposition == 'not_pay').mean():.2f}"
    )


if __name__ == "__main__":
    main()
