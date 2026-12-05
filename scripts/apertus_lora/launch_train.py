
# /// script
# requires-python = ">=3.12"
# dependencies = ["huggingface_hub>=1.0", "python-dotenv"]
# ///
"""Start the QLoRA job on a Hugging Face GPU (billed to the HF_TOKEN account).
    python -m uv run scripts/apertus_lora/launch_train.py --max-steps 5      # smoke test first
    python -m uv run scripts/apertus_lora/launch_train.py                     # full run
Needs sft/train.jsonl in OCR_REPO (build_sft.py), and write access for the adapter repo OUT_REPO."""

import argparse
import os
from pathlib import Path

from dotenv import load_dotenv
from huggingface_hub import HfApi

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--max-steps", type=int, default=0)
ap.add_argument("--flavor", default="a10g-small")
ap.add_argument("--base", default="swiss-ai/Apertus-v1.5-8B")
a = ap.parse_args()
load_dotenv(HERE.parents[1] / ".env")
token = os.environ.get("HF_TOKEN")
if not token:
    raise SystemExit("HF_TOKEN is missing in .env")
repo = os.environ["OCR_REPO"]
user = repo.split("/")[0]
job = HfApi(token=token).run_uv_job(
    str(HERE / "train.py"),
    script_args=["--max-steps", str(a.max_steps)] if a.max_steps else [],
    flavor=a.flavor,
    env={
        "OCR_REPO": repo,
        "OUT_REPO": os.environ.get("OUT_REPO", f"{user}/apertus-8b-invoice-lora"),
        "BASE_MODEL": a.base,
        "HF_HUB_DISABLE_XET": "1",
        "MAXLEN": os.environ.get("MAXLEN", "8192"),
        "SFT_PATH": os.environ.get("SFT_PATH", "sft/train.jsonl"),
    },
    secrets={"HF_TOKEN": token},
    timeout="3h",
)
print("started", job.id, job.url)
