"""python -m invoice_triage.export --audit out/test/audit --out out/export [--reviews reviews.json]"""

import argparse
import json
from datetime import date
from pathlib import Path

from invoice_triage.export import bexio, ledger, pain001
from invoice_triage.export.invoice import build


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audit", required=True)
    ap.add_argument("--out", default="out/export")
    ap.add_argument("--reviews", help="JSON {invoice_id: {reviewer, action, payment_status, ...}}")
    ap.add_argument("--execution-date", default=date.today().isoformat())
    a = ap.parse_args()
    out = Path(a.out)
    (out / "invoices").mkdir(parents=True, exist_ok=True)
    (out / "bexio").mkdir(exist_ok=True)
    reviews = json.loads(Path(a.reviews).read_text(encoding="utf-8")) if a.reviews else {}
    invs = []
    for f in sorted(Path(a.audit).glob("*.json")):
        inv = build(json.loads(f.read_text(encoding="utf-8")), reviews.get(f.stem))
        (out / "invoices" / f"{inv['invoice_id']}.json").write_text(
            json.dumps(inv, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        invs.append(inv)
    ledger.write_csv(invs, out / "ledger.csv")
    ledger.write_xlsx(invs, out / "ledger.xlsx")
    xml, skipped = pain001.build(
        [i for i in invs if i["payment"]["status"] == "approved"],
        a.execution_date,
        f"SANDBOX-{date.today():%Y%m%d}",
    )
    (out / "payment_batch_SANDBOX.pain001.xml").write_bytes(xml)
    for inv in invs:
        if inv["payment"]["status"] == "approved":
            (out / "bexio" / f"{inv['invoice_id']}.json").write_text(
                json.dumps(bexio.draft(inv), ensure_ascii=False, indent=1), encoding="utf-8"
            )
    print(
        f"{len(invs)} invoices; approved {sum(i['payment']['status'] == 'approved' for i in invs)}; skipped from batch {skipped}"
    )


if __name__ == "__main__":
    main()
