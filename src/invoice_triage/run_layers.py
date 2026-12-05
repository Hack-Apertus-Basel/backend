"""Post-process a main-pipeline run with the upgrade layers. Reads main's audit files, changes none of them.

    uv run python -m invoice_triage.run            --split test --nvidia     # main, unchanged (writes out/test/audit)
    uv run python -m invoice_triage.run_layers     --split test [--lines] [--pdfa3]

Adds, under out/<split>/layers/: OCR-text injection guard, printed-value check, per-invoice invoice.json,
ledger CSV/XLSX, optional line items (one extra Apertus call per invoice) and optional PDF/A-3 archives.
The Kaggle submission.csv written by main is NOT touched; a guard hit only changes the layers' own decision.
"""

import argparse
import json
from pathlib import Path

from invoice_triage.eval.printed import not_found_report
from invoice_triage.export import ledger, pdfa3
from invoice_triage.export.invoice import build
from invoice_triage.export.pain001 import DEBTOR
from invoice_triage.guard.ocr_guard import scan_ocr_text
from invoice_triage.ingest.prepare import prepare


def text_of(prep: dict) -> str:
    return (
        "\n".join("\n".join(p) for p in prep["ocr_lines"]) + "\n" + (prep.get("text_layer") or "")
    )


def guard_flag(hit) -> dict:
    return {
        "code": "prompt_injection",
        "rule": "G1",
        "severity": "block",
        "message": f"The invoice text tries to steer the decision ({', '.join(hit.matched_patterns)}).",
        "fix": "Do not pay. Send to a human with the original document.",
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test")
    ap.add_argument("--out", default="out")
    ap.add_argument(
        "--lines", action="store_true", help="extract line items with Apertus (extra calls)"
    )
    ap.add_argument(
        "--pdfa3", action="store_true", help="build PDF/A-3 archives for invoices that qualify"
    )
    a = ap.parse_args()
    root = Path(a.out) / a.split
    out = root / "layers"
    (out / "invoices").mkdir(parents=True, exist_ok=True)
    if a.pdfa3:
        (out / "pdfa3").mkdir(exist_ok=True)
    chat = model = None
    if a.lines:
        from invoice_triage.extract.apertus import _chat, _model

        chat, model = _chat, _model()
    from invoice_triage.extract.lines import extract_lines

    invs, texts, exts, guard_hits, built, skipped = [], {}, {}, [], 0, {}
    for f in sorted((root / "audit").glob("*.json")):
        audit = json.loads(f.read_text(encoding="utf-8"))
        pdf = Path("data") / a.split / f"{audit['id']}.pdf"
        prep = prepare(pdf)
        text = texts[audit["id"]] = text_of(prep)
        exts[audit["id"]] = audit.get("extraction") or {}
        hit = scan_ocr_text(text)
        if not hit.clean:
            audit = {
                **audit,
                "disposition": "not_pay",
                "flags": [*audit.get("flags", []), guard_flag(hit)],
            }
            guard_hits.append(audit["id"])
        inv = build(audit, source_file=pdf.name)
        lines = extract_lines(prep, exts[audit["id"]], chat, model) if a.lines else None
        if lines:
            inv["lines"] = lines
        (out / "invoices" / f"{inv['invoice_id']}.json").write_text(
            json.dumps(inv, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        if a.pdfa3 and inv["decision"] == "pay":
            try:
                data = pdfa3.build(inv, pdf.read_bytes(), DEBTOR, lines=lines)
                (out / "pdfa3" / f"{inv['invoice_id']}.pdf").write_bytes(data)
                (out / "pdfa3" / f"{inv['invoice_id']}.audit.json").write_text(
                    json.dumps(inv, ensure_ascii=False, indent=1), encoding="utf-8"
                )  # the audit record stays beside the PDF: a Factur-X file carries one XML only
                built += 1
            except ValueError as exc:
                skipped[inv["invoice_id"]] = str(exc)
        invs.append(inv)
    ledger.write_csv(invs, out / "ledger.csv")
    ledger.write_xlsx(invs, out / "ledger.xlsx")
    report = not_found_report(exts, texts)
    summary = {
        "invoices": len(invs),
        "pay": sum(i["decision"] == "pay" for i in invs),
        "guard_hits": guard_hits,
        "not_found_rate": {k: round(v["not_found_rate"], 3) for k, v in report.items()},
        "not_found_ids": {k: v["ids_not_found"] for k, v in report.items() if v["ids_not_found"]},
        "lines_ok": sum(bool(i.get("lines", {}).get("check", {}).get("ok")) for i in invs)
        if a.lines
        else None,
        "pdfa3_built": built if a.pdfa3 else None,
        "pdfa3_skipped": skipped,
    }
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(
        json.dumps(
            {k: v for k, v in summary.items() if k != "not_found_ids"}, ensure_ascii=False, indent=1
        )
    )


if __name__ == "__main__":
    main()
