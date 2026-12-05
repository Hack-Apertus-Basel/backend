
# /// script
# requires-python = ">=3.12"
# dependencies = ["huggingface_hub>=1.0", "python-dotenv"]
# ///
"""Start infer.py on a Hugging Face GPU. Example (8B + adapter on the held-out prompts):
python -m uv run scripts/apertus_lora/launch_infer.py --tag lora-r1 --adapter <user>/apertus-8b-invoice-lora"""

import argparse
import os
from pathlib import Path

from dotenv import load_dotenv
from huggingface_hub import HfApi

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--tag", required=True)
ap.add_argument("--adapter", default="")
ap.add_argument("--prompts", default="sft/heldout_prompts.jsonl")
ap.add_argument("--flavor", default="a10g-small")
ap.add_argument(
    "--quant", choices=["4bit", "bf16"], default="4bit", help="4bit = same base as training"
)
a = ap.parse_args()
load_dotenv(HERE.parents[1] / ".env")
token = os.environ.get("HF_TOKEN")
if not token:
    raise SystemExit("HF_TOKEN is missing in .env")
job = HfApi(token=token).run_uv_job(
    str(HERE / "infer.py"),
    flavor=a.flavor,
    secrets={"HF_TOKEN": token},
    timeout="3h",
    env={
        "OCR_REPO": os.environ["OCR_REPO"],
        "TAG": a.tag,
        "ADAPTER": a.adapter,
        "PROMPTS_PATH": a.prompts,
        "QUANT": a.quant,
        "HF_HUB_DISABLE_XET": "1",
    },
)
print("started", job.id, job.url)
