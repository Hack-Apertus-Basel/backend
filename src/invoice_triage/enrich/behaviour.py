"""How a supplier normally behaves, and what about an invoice is unusual for it.

Plain code over the paid-invoice history and the invoices read so far. These are "worth a look"
signals for the clerk: on the 400 training invoices they do not separate paid from refused (an
amount over 3x the usual one was paid 40 times and refused 22 times), so they never change the
pay / not_pay decision.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from datetime import date
from itertools import pairwise
from statistics import median

URGENT = re.compile(
    r"\b(urgent|urgente|dringend|sofort|immédiat\w*|immediat\w*|subito|immediately|asap|"
    r"last reminder|letzte mahnung|dernier rappel|ultimo sollecito)\b",
    re.IGNORECASE,
)


def _day(s: str | None) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10]) if s else None
    except ValueError:
        return None


def _lev(a: str, b: str) -> int:
    row = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev, row[0] = row[:], i
        for j, cb in enumerate(b, 1):
            row[j] = min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + (ca != cb))
    return row[-1]


def approval_limit() -> float:
    return float(os.environ.get("APPROVAL_LIMIT", "10000"))


def history(e: dict) -> list[dict]:
    """Every invoice we know from this supplier: paid ones from the database and ones read here."""
    rows = [
        {
            "number": str(p.get("invoice_number") or ""),
            "issued_on": p.get("issued_on"),
            "total": p.get("total"),
            "currency": p.get("currency"),
            "source": "paid",
            "id": None,
        }
        for p in e.get("paid") or []
    ]
    rows += [
        {
            "number": str(i.get("number") or ""),
            "issued_on": i.get("issued_on"),
            "total": i.get("total"),
            "currency": i.get("currency"),
            "source": "invoice",
            "id": i.get("id"),
        }
        for i in e.get("invoices") or []
    ]
    return sorted(rows, key=lambda r: str(r["issued_on"] or ""))


def profile(e: dict) -> dict:
    """Usual amount, rhythm and payment time of a supplier, learned from its paid invoices."""
    paid = [p for p in e.get("paid") or [] if p.get("total")]
    currency = Counter(p.get("currency") for p in paid).most_common(1)
    currency = currency[0][0] if currency else None
    totals = [float(p["total"]) for p in paid if p.get("currency") == currency]
    issued = sorted(d for d in (_day(p.get("issued_on")) for p in paid) if d)
    gaps = [(b - a).days for a, b in pairwise(issued) if (b - a).days > 0]
    pay_days = [
        (pd - iss).days
        for p in paid
        if (pd := _day(p.get("paid_on"))) and (iss := _day(p.get("issued_on")))
    ]
    months = Counter(
        str(r["issued_on"])[:7] for r in history(e) if _day(r["issued_on"]) is not None
    )
    return {
        "paid_count": len(paid),
        "currency": currency,
        "median": round(median(totals), 2) if totals else None,
        "low": min(totals) if totals else None,
        "high": max(totals) if totals else None,
        "interval_days": round(median(gaps)) if gaps else None,
        "pay_days": round(median(pay_days)) if pay_days else None,
        "months": [{"month": m, "count": n} for m, n in sorted(months.items())],
        "amounts": [
            {k: r[k] for k in ("number", "issued_on", "total", "currency", "source", "id")}
            for r in history(e)
            if r["total"] is not None
        ],
        "iban": e.get("iban"),
        "ibans_seen": sorted(e.get("ibans_seen") or []),
    }


def signals(invoice: dict, e: dict, text: str = "", category: str | None = None) -> list[dict]:
    """Unusual things about one invoice, compared with its supplier's history.

    `invoice` has id, number, issued_on, due_on, total, currency (the extraction plus id).
    """
    out: list[dict] = []
    prof = profile(e)
    total = invoice.get("total")
    total = float(total) if isinstance(total, int | float) else None
    cur = invoice.get("currency")
    issued, due = _day(invoice.get("issued_on")), _day(invoice.get("due_on"))
    others = [r for r in history(e) if r["id"] != invoice.get("id")]

    def add(code: str, title: str, detail: str) -> None:
        out.append({"code": code, "title": title, "detail": detail})

    med = prof["median"]
    # Only outside everything paid so far AND far from the median: the training data's amounts per
    # supplier spread widely, so a ratio alone flags too much.
    outside = (
        total is not None and prof["low"] is not None and not prof["low"] <= total <= prof["high"]
    )
    if total and med and outside and cur == prof["currency"] and prof["paid_count"] >= 3:
        ratio = total / med
        usual = f"Usually {cur} {prof['low']:,.0f} to {prof['high']:,.0f} ({prof['paid_count']} paid invoices)"
        if ratio > 3:
            add(
                "amount_high",
                "Amount far above usual",
                f"{usual}. This one is {ratio:.0f}x the median.",
            )
        elif ratio < 1 / 3:
            add(
                "amount_low",
                "Amount far below usual",
                f"{usual}. This one is {ratio:.2f}x the median.",
            )

    number = str(invoice.get("number") or "")
    for r in others:
        if (
            r["source"] == "invoice"
            and number
            and r["number"] == number
            and total
            and r["total"]
            and abs(float(r["total"]) - total) < 0.01
        ):
            add(
                "duplicate_received",
                "Received twice",
                f"Invoice {number} with the same amount was already read ({r['id']}). Pay it once.",
            )
            break
    for r in others:
        if (
            number
            and r["number"]
            and r["number"] != number
            and _lev(r["number"], number) <= 2
            and total
            and r["total"]
            and abs(float(r["total"]) - total) <= 0.005 * total
            # Resubmitted copies keep the date; sequential invoices a month apart are normal.
            and (not issued or not (d := _day(r["issued_on"])) or abs((d - issued).days) <= 14)
        ):
            when = f", issued {r['issued_on']}" if r["issued_on"] else ""
            add(
                "near_duplicate",
                "Looks like an earlier invoice",
                f"{r['number']}{when}: same amount and date, invoice number differs slightly.",
            )
            break

    if issued and due and 0 <= (due - issued).days <= 7:
        add("urgent", "Very short payment term", f"Due {(due - issued).days} days after issue.")
    elif m := URGENT.search(text or ""):
        add("urgent", "Pushes for urgent payment", f'The invoice says "{m.group(0)}".')

    gap = prof["interval_days"]
    before = [
        d
        for r in others
        if r["number"] != number and (d := _day(r["issued_on"])) and issued and d <= issued
    ]
    if issued and gap and gap >= 20 and before:
        since = (issued - max(before)).days
        if since < 0.35 * gap:
            add(
                "frequency",
                "Arrived sooner than usual",
                f"{since} days after the previous invoice; usually about every {gap} days.",
            )

    usual_cats = Counter(
        i.get("category")
        for i in e.get("invoices") or []
        if i.get("category") not in (None, "Other")
    )
    if category and category != "Other" and sum(usual_cats.values()) >= 3:
        top, n = usual_cats.most_common(1)[0]
        if top != category and n >= 3:
            add(
                "category",
                "Unusual purchase",
                f"Billed as {category}; this supplier usually bills {top}.",
            )

    limit = approval_limit()
    if issued and total and total < limit:
        near = [
            float(r["total"])
            for r in others
            if r["total"]
            and r["currency"] == cur
            and (d := _day(r["issued_on"]))
            and abs((d - issued).days) <= 7
            and float(r["total"]) < limit
        ]
        if near and total + sum(near) >= limit:
            add(
                "split",
                "Possibly split to stay under the approval limit",
                f"{len(near) + 1} invoices within 7 days, each under {cur} {limit:,.0f}, "
                f"together {cur} {total + sum(near):,.2f}.",
            )
    return out
