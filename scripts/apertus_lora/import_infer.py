# ruff: noqa: SIM115  (one-off GPU training scripts)
"""Put infer.py answers into the pipeline's Apertus cache, so run.py scores them like gateway answers.

    uv run python scripts/apertus_lora/import_infer.py --outputs outputs.jsonl --prompts heldout_prompts.jsonl --model apertus-v1-5-8b-lora
    uv run python -m invoice_triage.run --split train --nvidia --model apertus-v1-5-8b-lora --ids $(cat out/fold0_ids.txt) --out out_lora
Same parsing and schema validation as extract.apertus.extract; an answer that still fails is cached as an
empty extraction with its error, exactly as a failed gateway answer would be."""

import argparse
import hashlib
import json

from pydantic import ValidationError

from invoice_triage.cachefile import write_cache
from invoice_triage.extract.apertus import CACHE, PROMPT_VERSION, SYSTEM, _parse_json
from utils.models import InvoiceExtraction

ap = argparse.ArgumentParser()
ap.add_argument("--outputs", required=True)
ap.add_argument("--prompts", required=True)
ap.add_argument("--model", required=True)
a = ap.parse_args()
prompts = {(p["id"], p["variant"]): p for p in map(json.loads, open(a.prompts, encoding="utf-8"))}
ok = bad = 0
for o in map(json.loads, open(a.outputs, encoding="utf-8")):
    p = prompts[(o["id"], o["variant"])]
    assert p["system"] == SYSTEM and p["prompt_version"] == PROMPT_VERSION, (
        "prompts were built from another prompt version"
    )
    key = hashlib.sha256(f"{PROMPT_VERSION}|{a.model}|{SYSTEM}|{p['user']}".encode()).hexdigest()[
        :24
    ]
    meta = {
        "model": a.model,
        "prompt_version": PROMPT_VERSION,
        "attempts": o.get("attempts", 1),
        "error": None,
        "raw": o["raw"],
    }
    try:
        data = _parse_json(o["raw"])
        checks = data.pop("_checks", None)
        ext = InvoiceExtraction.model_validate(data).model_dump(mode="json")
        ext["_checks"] = checks if isinstance(checks, dict) else {}
        ok += 1
    except (ValueError, ValidationError) as exc:
        ext = InvoiceExtraction().model_dump(mode="json")
        ext["_checks"] = {}
        meta["error"] = str(exc)[:500]
        bad += 1
    write_cache(CACHE / f"{o['id']}-{key}.json", {"extraction": ext, "meta": meta})
print(f"cached {ok} parsed, {bad} failed, model={a.model}")
