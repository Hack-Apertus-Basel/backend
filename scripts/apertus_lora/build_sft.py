# ruff: noqa: SIM115  (one-off GPU training scripts)
"""Build the LoRA training file from the pipeline's OWN prompts, so the 8B learns on what it sees at run time.

    uv run python scripts/apertus_lora/build_sft.py --audit out/train/audit --held-out 0 --out data/derived/sft

For every train invoice outside the held-out fold:
  system    = extract.apertus.SYSTEM                       (prompt a1-v5, unchanged)
  user      = extract.apertus.build_user_prompt(prep)       (RapidOCR + text layer + Nemotron + QR, as run.py --nvidia)
  assistant = the correct fields from train.csv, plus `_checks` (printed VAT lines) taken from the 70B's
              audit ONLY where the 70B read subtotal and total right; otherwise `_checks` is {} so the
              8B never learns wrong VAT lines. Rules R11/R12 read `_checks`, so it must stay in the target.
The held-out fold (k=5, seed 0, eval/folds.py) is never written: it is the score set for 8B vs 70B.

Values the readings do not show (eval/printed.py on the whole user prompt, QR payload included):
  - a CRITICAL field (iban, total, number, uid, reference) not visible -> the example is DROPPED.
    Never null it: null means "not printed" and makes the invoice not_pay (R2, R6, R9, R10).
  - a minor field (issued_on, subtotal, issuer.name) not visible -> kept, its value is MASKED
    (char spans in `mask`, no loss in train.py). due_on is never masked: the prompt asks to compute it.
"""

import argparse
import csv
import json
from pathlib import Path

from invoice_triage.eval.folds import assign_folds
from invoice_triage.eval.printed import is_printed
from invoice_triage.extract.apertus import PROMPT_VERSION, SYSTEM, build_user_prompt
from invoice_triage.ingest.prepare import nemotron_text, prepare

CRITICAL = ("payment.iban", "total", "number", "issuer.uid", "payment.reference")
MINOR = ("issued_on", "subtotal", "issuer.name")


def _get(d: dict, path: str):
    for part in path.split("."):
        d = d.get(part) if isinstance(d, dict) else None
    return d


def _span(content: str, path: str, value) -> list[int] | None:
    """Character span of the value of `path` inside the serialised JSON target."""
    needle = f'"{path.split(".")[-1]}": ' + json.dumps(value, ensure_ascii=False)
    at = content.find(needle)
    if at < 0:
        return None
    start = at + len(needle) - len(json.dumps(value, ensure_ascii=False))
    return [start, at + len(needle)]


def _same(a, b) -> bool:
    try:
        return a is not None and b is not None and abs(float(a) - float(b)) < 0.005
    except (TypeError, ValueError):
        return False


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gold", default="data/train.csv")
    ap.add_argument("--audit", default="out/train/audit", help="70B run on train, for _checks")
    ap.add_argument("--held-out", type=int, default=0)
    ap.add_argument("--out", default="data/derived/sft")
    ap.add_argument("--name", default="train.jsonl")
    ap.add_argument(
        "--cached-only",
        action="store_true",
        help="skip invoices whose OCR is not cached yet (smoke tests)",
    )
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    rows = list(csv.DictReader(open(a.gold, encoding="utf-8")))
    folds = assign_folds({r["id"]: r["disposition"] for r in rows})
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    n = with_checks = no_nv = 0
    dropped: dict[str, int] = {}
    masked: dict[str, int] = {}
    with (out / a.name).open("w", encoding="utf-8") as fh:
        for r in rows:
            if folds[r["id"]] == a.held_out:
                continue
            if a.cached_only and not (Path("data/cache/prepare") / f"{r['id']}.json").exists():
                continue
            if a.limit and n >= a.limit:
                break
            prep = prepare(Path("data/train") / f"{r['id']}.pdf")
            nv = nemotron_text(r["id"])
            no_nv += nv is None
            user = build_user_prompt({**prep, "nv_text": nv})
            target = json.loads(r["extraction"])
            hidden = [f for f in CRITICAL if is_printed(f, _get(target, f), user) is False]
            if hidden:
                for f in hidden:
                    dropped[f] = dropped.get(f, 0) + 1
                continue
            checks = {}
            audit = Path(a.audit) / f"{r['id']}.json"
            if audit.exists():
                d = json.loads(audit.read_text(encoding="utf-8"))
                ext = d.get("extraction") or {}
                if _same(ext.get("subtotal"), target.get("subtotal")) and _same(
                    ext.get("total"), target.get("total")
                ):
                    checks = d.get("checks_extra") or {}
            with_checks += bool(checks)
            target["_checks"] = checks
            content = json.dumps(target, ensure_ascii=False)
            mask = []
            for f in MINOR:
                if is_printed(f, _get(target, f), user) is False:
                    span = _span(content, f, _get(target, f))
                    if span:
                        mask.append(span)
                        masked[f] = masked.get(f, 0) + 1
            msgs = [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": user},
                {"role": "assistant", "content": content},
            ]
            fh.write(
                json.dumps(
                    {
                        "id": r["id"],
                        "prompt_version": PROMPT_VERSION,
                        "messages": msgs,
                        "mask": mask,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            n += 1
    held = sorted(i for i, f in folds.items() if f == a.held_out)
    (out / "heldout_ids.txt").write_text("\n".join(held) + "\n", encoding="utf-8")
    print(
        f"train examples {n} (held-out fold {a.held_out}: {len(held)} ids) | _checks kept {with_checks} | no Nemotron {no_nv}"
    )
    print(
        f"dropped (critical value not visible): {sum(dropped.values())} by field {dropped} | masked minor values: {masked}"
    )


if __name__ == "__main__":
    main()
