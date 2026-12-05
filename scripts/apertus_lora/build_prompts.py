
"""Prompts for the held-out invoices, byte-identical to what run.py sends (3 vote variants each).

uv run python scripts/apertus_lora/build_prompts.py --ids-file out/fold0_ids.txt --out data/derived/sft/heldout_prompts.jsonl
"""

import argparse
import json
from pathlib import Path

from invoice_triage.extract.apertus import PROMPT_VERSION, SYSTEM, build_user_prompt
from invoice_triage.ingest.prepare import nemotron_text, prepare

ap = argparse.ArgumentParser()
ap.add_argument("--ids-file", required=True)
ap.add_argument("--split", default="train")
ap.add_argument("--votes", type=int, default=3)
ap.add_argument("--out", required=True)
a = ap.parse_args()
ids = Path(a.ids_file).read_text(encoding="utf-8").split()
with open(a.out, "w", encoding="utf-8") as fh:
    for i in ids:
        prep = {**prepare(Path("data") / a.split / f"{i}.pdf"), "nv_text": nemotron_text(i)}
        user = build_user_prompt(prep)
        for v in range(a.votes):  # same suffix as extract(..., variant=v)
            u = user + (f"\n\n(independent reading #{v + 1})" if v else "")
            fh.write(
                json.dumps(
                    {
                        "id": i,
                        "variant": v,
                        "prompt_version": PROMPT_VERSION,
                        "system": SYSTEM,
                        "user": u,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
print(len(ids), "invoices x", a.votes, "->", a.out)
