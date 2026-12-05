"""Apertus reads the OCR text of one invoice and returns the schema JSON.

Temperature 0, the JSON is validated against utils.models.InvoiceExtraction, and one repair
retry quotes the validation error back to the model. Answers are cached by a hash of the
prompt in data/cache/llm/, so a rerun is reproducible and costs nothing.
"""

import hashlib
import json
import os
import re
import time
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI
from pydantic import ValidationError

from invoice_triage.cachefile import read_cache, write_cache
from invoice_triage.extract.fewshot import FEWSHOT_VERSION
from utils.models import InvoiceExtraction

CACHE = Path("data/cache/llm")
PROMPT_VERSION = "a1-v5"

SYSTEM = """You read invoices received by Elsinore Research AG (Austrasse 39, 4052 Basel, CH).
Elsinore is the CUSTOMER. The issuer is the VENDOR that sends the invoice: its name is in the
letterhead, the footer and next to "Konto / Zahlbar an", "Payable to", "Compte / Payable à".
Never put Elsinore's name, address or UID (CHE-030.006.295) in "issuer".
You get the OCR text of every page (OCR can drop spaces and umlauts) and, when present, the
decoded Swiss QR-bill payload, which is machine-exact. Return ONE JSON object, nothing else.

Fields (null when the invoice does not print the value):
{"number": invoice number as printed (e.g. "0030/2025", "00067", "2025-0011"),
 "issued_on": invoice date "YYYY-MM-DD", "due_on": payment due date "YYYY-MM-DD"
   (if only "payable within N days" is printed, compute issued_on + N days),
 "currency": "CHF" or "EUR",
 "issuer": {"name": the VENDOR's legal name (never Elsinore), copied with its exact spelling,
   "address": {"street": street without number, "house_number": as printed, "zip": postal code,
     "city": city exactly as printed, with a canton or district if printed ("Ecublens VD"), "country": ISO code like "CH", "DE", "IT" (from the address or the country printed)},
   "uid": Swiss company id "CHE-123.456.789" (drop MWST/TVA/IVA/VAT suffix; null if none printed)},
 "subtotal": net total before VAT as printed (the line "Total excl. VAT", "Netto", "Totale netto",
   "Zwischentotal"; NOT the base of one VAT rate when there are several), "total": gross total to pay as printed,
 "payment": {"iban": IBAN without spaces, "reference": payment reference without spaces
   (27-digit QR reference or RF creditor reference; null if none printed)},
 "_checks": {"vat_amount": the total VAT amount exactly as PRINTED (copy, never compute),
   "vat_lines": [[rate_percent, base, vat_amount], ...] copied from the printed VAT summary
   (rate as percent, e.g. 8.1)}}
JSON values must be literals: never write arithmetic like 100 * 0.081.

Rules:
- Copy what is PRINTED, even when it is wrong or misspelled (typos in names, a total that does not
  add up). Never correct a value. The UID of Elsinore (CHE-030.006.295) is the customer's, not the vendor's.
- Amounts: 23'086.26, 23.086,26 and 23 086,26 all mean 23086.26. Numbers in JSON, no quotes.
- Restore spaces and accents in names and addresses that OCR glued or dropped (the QR payload
  spells the creditor exactly; use it when it matches the printed vendor).
- A value that is not printed on the invoice is null. Do not invent one.
- Never compute a missing value: if no invoice number is printed next to a label such as
  "Rechnung Nr.", "Invoice #", "Facture N°", "Fattura n.", "number" is null; if no gross total line
  ("Total", "Amount due", "Totale documento", "Montant TTC") is printed, "total" is null even if you
  could add net and VAT yourself. Missing values matter: they decide whether the invoice is paid.
- "uid" is only a Swiss UID starting with CHE (foreign VAT numbers like IT..., DE..., LU... are not UIDs).
- "reference" is only a 27-digit QR reference or an RF reference; an invoice number or a free text
  ("Causale", "Rechnung 0012") is not a reference."""


def _client() -> OpenAI:
    load_dotenv()
    return OpenAI(
        base_url=os.environ["LLM_BASE_URL"], api_key=os.environ["LLM_API_KEY"], timeout=300
    )


def _model() -> str:
    load_dotenv()
    return os.environ.get("LLM_NAME", "apertus-v1-5-70b")


def build_user_prompt(prep: dict) -> str:
    parts = []
    for i, lines in enumerate(prep["ocr_lines"], 1):
        parts.append(f"=== OCR page {i} ===\n" + "\n".join(lines))
    if prep.get("text_layer"):
        parts.append("=== PDF text layer (exact) ===\n" + prep["text_layer"][:12000])
    if prep.get("nv_text"):
        parts.append(
            "=== Second reading: NVIDIA Nemotron Parse (keeps spaces, accents and table layout; "
            "trust it for names and addresses, but take digits of IBAN and reference from the QR bill "
            "or the OCR above when they differ) ===\n" + prep["nv_text"][:12000]
        )
    if prep.get("qr_bill"):
        parts.append(
            "=== Swiss QR-bill payload (exact) ===\n"
            + json.dumps(prep["qr_bill"], ensure_ascii=False)
        )
    return "\n\n".join(parts)


_EXPR = re.compile(r":\s*([-\d.\s*+/()]+?)\s*=\s*(-?[\d.]+)")


def _parse_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    body = text[start : end + 1]
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        # The model sometimes writes "vat_amount": 100 * 0.081 = 8.1; keep the result.
        fixed = _EXPR.sub(r": \2", body)
        try:
            return json.loads(fixed)
        except json.JSONDecodeError:
            # Last resort: drop the unscored _checks block and parse the rest.
            cut = re.sub(r',\s*"_checks"\s*:\s*\{.*\}\s*(?=\}\s*$)', "", fixed, flags=re.DOTALL)
            return json.loads(cut)


def _chat(messages: list[dict], model: str) -> str:
    client = _client()
    for attempt in range(5):
        try:
            r = client.chat.completions.create(
                model=model, messages=messages, temperature=0, max_tokens=2000
            )
            return r.choices[0].message.content or ""
        except Exception as exc:  # gateway 502 / timeouts: back off and retry
            if attempt == 4:
                raise
            time.sleep(5 * 2**attempt)
            last = exc  # noqa: F841
    return ""


def extract(
    prep: dict, model: str | None = None, variant: int = 0, hints: str | None = None
) -> tuple[dict, dict]:
    """Returns (extraction dict valid for the schema, plus `_checks`; meta with raw output).

    `hints`: same-vendor layout hints (extract/fewshot.py). They are part of the prompt, so of the
    cache key; without hints the prompt and the key are exactly the zero-shot ones.
    """
    model = model or _model()
    user = build_user_prompt(prep)
    if hints:
        user += "\n\n" + hints
    if variant:
        user += f"\n\n(independent reading #{variant + 1})"
    key = hashlib.sha256(f"{PROMPT_VERSION}|{model}|{SYSTEM}|{user}".encode()).hexdigest()[:24]
    path = CACHE / f"{prep['id']}-{key}.json"  # variant is part of the prompt, so of the key
    cached = read_cache(path)
    if cached is not None and "extraction" in cached:
        return cached["extraction"], cached["meta"]
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
    raw = _chat(messages, model)
    version = PROMPT_VERSION + (f"+{FEWSHOT_VERSION}" if hints else "")
    meta = {"model": model, "prompt_version": version, "attempts": 1, "error": None}
    ext = None
    for attempt in range(2):
        try:
            data = _parse_json(raw)
            checks = data.pop("_checks", None)
            checks = checks if isinstance(checks, dict) else {}
            ext = InvoiceExtraction.model_validate(data).model_dump(mode="json")
            ext["_checks"] = checks
            break
        except (ValueError, ValidationError) as exc:
            meta["error"] = str(exc)[:500]
            if attempt == 1:
                break
            messages += [
                {"role": "assistant", "content": raw},
                {
                    "role": "user",
                    "content": f"That was not valid: {str(exc)[:800]}\nReturn the corrected JSON only.",
                },
            ]
            raw = _chat(messages, model)
            meta["attempts"] = 2
    if ext is None:
        ext = InvoiceExtraction().model_dump(mode="json")
        ext["_checks"] = {}
    else:
        meta["error"] = None
    meta["raw"] = raw
    write_cache(path, {"extraction": ext, "meta": meta})
    return ext, meta


_LEAVES = [
    ("number",),
    ("issued_on",),
    ("due_on",),
    ("currency",),
    ("subtotal",),
    ("total",),
    ("issuer", "name"),
    ("issuer", "uid"),
    ("issuer", "address", "street"),
    ("issuer", "address", "house_number"),
    ("issuer", "address", "zip"),
    ("issuer", "address", "city"),
    ("issuer", "address", "country"),
    ("payment", "iban"),
    ("payment", "reference"),
]


def _leaf(d: dict, path: tuple):
    for k in path:
        d = (d or {}).get(k)
    return d


def _set_leaf(d: dict, path: tuple, value) -> None:
    for k in path[:-1]:
        d = d.setdefault(k, {})
    d[path[-1]] = value


def extract_vote(
    prep: dict, model: str | None = None, n: int = 3, hints: str | None = None
) -> tuple[dict, dict]:
    """Self-consistency: n independent readings, field-by-field majority (ties: first reading).

    The gateway is not fully deterministic even at temperature 0 (about 10 % of dates differ
    between two calls), so a vote over three readings removes one-off misreadings.
    """
    import copy
    from collections import Counter

    readings = [extract(prep, model, variant=i, hints=hints) for i in range(n)]
    ok = [r for r in readings if not r[1].get("error")]
    if not ok:  # every reading broke (e.g. a runaway digit string): more variants, then no 2nd text
        more = [extract(prep, model, variant=i, hints=hints) for i in range(n, n + 2)]
        if prep.get("nv_text"):
            plain = {k: v for k, v in prep.items() if k != "nv_text"}
            more += [extract(plain, model, variant=i, hints=hints) for i in range(n)]
        ok = [r for r in more if not r[1].get("error")]
        readings = ok or readings
    if ok and len(ok) < len(readings):  # a reading that failed to parse must not win the vote
        readings = ok
    base = copy.deepcopy(readings[0][0])
    changed = []
    for path in _LEAVES:
        values = [_leaf(r[0], path) for r in readings]
        counts = Counter(json.dumps(v, ensure_ascii=False) for v in values)
        top, freq = counts.most_common(1)[0]
        if freq > 1 and json.loads(top) != values[0]:
            _set_leaf(base, path, json.loads(top))
            changed.append(".".join(path))
    base["_alt"] = {"total": [r[0].get("total") for r in readings if r[0].get("total") is not None]}
    meta = dict(readings[0][1])
    meta["votes"] = n
    meta["vote_changed"] = changed
    return base, meta
