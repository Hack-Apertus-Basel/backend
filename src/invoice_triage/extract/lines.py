"""Invoice line items: a SEPARATE Apertus pass. The Kaggle schema and submission.csv stay untouched.

Apertus reads the same OCR text and returns every printed line. Code then checks the lines against the
invoice's own totals (the extraction's subtotal is the anchor): lines are only trusted when they add up.
Unreconciled lines are kept for a human but never go into the EN 16931 PDF/A-3.
"""

import hashlib
import json
from pathlib import Path

from invoice_triage.export.invoice import decimal

LINES_VERSION = "lines-v1"
CACHE = Path("data/cache/lines")

SYSTEM = """You read invoices received by Elsinore Research AG (the CUSTOMER). Copy EVERY line item of the
invoice table, in the printed order, across all pages. Do not skip, merge, summarise or invent lines.
Skip header rows, page carry-overs, subtotal/VAT/total rows and notes under a line (delivery notes,
dates). Return ONE JSON object: {"lines": [ ... ]}, nothing else. Each line:
{"code": article code as printed or null, "description": text as printed,
 "quantity": number, "unit": unit as printed ("Stk", "h", "pcs", "lump sum", ...) or null,
 "unit_price": number (net per unit), "vat_rate": percent as printed for that line (8.1, 3.8, 2.6, 0) or null,
 "net_amount": the line amount as printed (net, excluding VAT)}.
Numbers are plain decimals with a dot ("12'500.50" -> 12500.50, "1.234,50" -> 1234.50).
Use null for a value that is not printed. Never compute a value that is not on the page."""

UNIT_CODES = {  # UN/ECE Recommendation 20
    "stk": "C62",
    "stück": "C62",
    "pcs": "C62",
    "pc": "C62",
    "pz": "C62",
    "ea": "C62",
    "units": "C62",
    "unit": "C62",
    "pce": "C62",
    "lump sum": "C62",
    "pauschal": "C62",
    "forfait": "C62",
    "h": "HUR",
    "std": "HUR",
    "hr": "HUR",
    "hrs": "HUR",
    "ore": "HUR",
    "stunden": "HUR",
    "kg": "KGM",
    "l": "LTR",
    "liter": "LTR",
    "m": "MTR",
    "m2": "MTK",
    "m²": "MTK",
    "m3": "MTQ",
    "m³": "MTQ",
    "kwh": "KWH",
    "day": "DAY",
    "tag": "DAY",
    "tage": "DAY",
    "t": "TNE",
}


def unit_code(unit) -> str:
    return UNIT_CODES.get(str(unit or "").strip().lower().rstrip("."), "C62")


def parse_lines(text: str) -> list[dict]:
    t = text.strip()
    a, b = t.find("{"), t.rfind("}")
    raw = json.loads(t[a : b + 1]).get("lines") or []
    out = []
    for i, r in enumerate(raw, 1):
        if not isinstance(r, dict):
            continue
        out.append(
            {
                "line_id": str(i),
                "code": (str(r["code"]).strip() or None)
                if r.get("code") not in (None, "")
                else None,
                "description": str(r.get("description") or "").strip(),
                "quantity": decimal(r.get("quantity")),
                "unit": r.get("unit"),
                "unit_code": unit_code(r.get("unit")),
                "unit_price": decimal(r.get("unit_price")),
                "vat_rate": decimal(r.get("vat_rate")),
                "net_amount": decimal(r.get("net_amount")),
            }
        )
    return out


def reconcile_lines(lines: list[dict], ext: dict, tol: float = 0.05) -> dict:
    """Do the lines add up to the invoice? ok means safe to use in a structured invoice."""
    sub, tot = decimal(ext.get("subtotal")), decimal(ext.get("total"))
    problems, bad = [], []
    if not lines:
        return {"ok": False, "problems": ["no lines"], "bad_lines": []}
    nets = [ln["net_amount"] for ln in lines]
    if any(n is None for n in nets):
        problems.append("a line has no amount")
    total_net = round(sum(n for n in nets if n is not None), 2)
    if sub is not None and abs(total_net - sub) > max(tol, 0.01 * len(lines)):
        if tot is not None and abs(total_net - tot) <= max(tol, 0.01 * len(lines)):
            problems.append(
                f"line amounts sum to {total_net}, which is the GROSS total, not the net {sub}"
            )
        else:
            problems.append(f"line amounts sum to {total_net}, invoice net is {sub}")
    for ln in lines:
        q, p, n = ln["quantity"], ln["unit_price"], ln["net_amount"]
        if None not in (q, p, n) and abs(round(q * p, 2) - n) > max(0.02, 0.005 * abs(n)):
            bad.append(ln["line_id"])
    if bad:
        problems.append(f"quantity x unit price != amount on lines {', '.join(bad)}")
    vat = 0.0
    for ln in lines:
        if ln["vat_rate"] is not None and ln["net_amount"] is not None:
            vat += ln["net_amount"] * ln["vat_rate"] / 100
    if (
        sub is not None
        and tot is not None
        and all(ln["vat_rate"] is not None for ln in lines)
        and abs(round(vat, 2) - (tot - sub)) > max(tol, 0.01 * len(lines))
    ):
        problems.append(f"line VAT {round(vat, 2)} != invoice VAT {round(tot - sub, 2)}")
    return {"ok": not problems, "problems": problems, "bad_lines": bad, "lines_net": total_net}


def tax_bands(lines: list[dict]) -> list[dict]:
    """VAT per rate from the lines, NET bases: these sum to the header net by construction."""
    by: dict[float, float] = {}
    for ln in lines:
        by[ln["vat_rate"]] = round(by.get(ln["vat_rate"], 0.0) + ln["net_amount"], 2)
    return [{"rate": r, "net": n, "vat": round(n * r / 100, 2)} for r, n in sorted(by.items())]


def extract_lines(prep: dict, ext: dict, chat, model: str = "apertus") -> dict:
    """chat(messages, model) -> str is injected (extract.apertus._chat in production). Cached by prompt hash."""
    from invoice_triage.extract.apertus import build_user_prompt

    user = build_user_prompt(prep)
    key = hashlib.sha256((LINES_VERSION + model + SYSTEM + user).encode()).hexdigest()[:24]
    f = CACHE / f"{prep['id']}-{key}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
    try:
        lines = parse_lines(chat(messages, model))
    except Exception as exc:  # noqa: BLE001  never lose the invoice: report and let a human read it
        return {
            "lines": [],
            "check": {"ok": False, "problems": [f"line extraction failed: {exc}"]},
            "version": LINES_VERSION,
        }
    out = {
        "lines": lines,
        "check": reconcile_lines(lines, ext),
        "version": LINES_VERSION,
        "model": model,
    }
    CACHE.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out
