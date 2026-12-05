# /// script
# requires-python = ">=3.12"
# dependencies = ["huggingface_hub>=1.0", "python-dotenv"]
# ///
"""Start one OCR job on a Hugging Face GPU (billed to the account whose HF_TOKEN is used).
One model, or several comma-separated models one after another on the same GPU (peak memory = the largest).
--guard <model> runs that text classifier last, as the injection guard over the readings (a flag, never a decision).
    ... launch.py "Qwen/Qwen3-VL-8B-Instruct,<parser model>" --split test --guard protectai/deberta-v3-base-prompt-injection-v2

    python -m uv run scripts/ocr_models/launch.py zai-org/GLM-OCR --split train --limit 2     # smoke test first
    python -m uv run scripts/ocr_models/launch.py <model> --split train --ids id1,id2,...    # the phone-photo sample
    python -m uv run scripts/ocr_models/launch.py Qwen/Qwen3-VL-8B-Instruct --split test --kind photo   # 88 test photos
    python -m uv run scripts/ocr_models/launch.py <model> --split test                       # the winner, all 200

Needs HF_TOKEN in backend/.env with read access to the dataset repo (or set OCR_REPO to your own copy).
a10g-small is about $1 per GPU hour; check the Jobs pricing page. One model per job, one job at a time.
"""

import argparse
import os
from pathlib import Path

from dotenv import load_dotenv
from huggingface_hub import HfApi

HERE = Path(__file__).resolve().parent


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("--split", choices=["train", "test"], default="train")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--ids")
    ap.add_argument(
        "--kind", choices=["photo", "scan", "digital"], help="only this kind of invoice"
    )
    ap.add_argument("--flavor", default="a10g-small")
    ap.add_argument(
        "--guard",
        help="text classifier run last over the readings, e.g. protectai/deberta-v3-base-prompt-injection-v2",
    )
    ap.add_argument(
        "--prompt", help="override the transcription prompt (e.g. a parser model's own prompt)"
    )
    args = ap.parse_args()
    load_dotenv(HERE.parents[1] / ".env")
    token = os.environ.get("HF_TOKEN")
    if not token:
        raise SystemExit("HF_TOKEN is missing: add HF_TOKEN=hf_... to backend/.env")
    extra = (
        (["--limit", str(args.limit)] if args.limit else [])
        + (["--ids", args.ids] if args.ids else [])
        + (["--kind", args.kind] if args.kind else [])
        + (["--guard", args.guard] if args.guard else [])
    )
    job = HfApi(token=token).run_uv_job(
        str(HERE / "job.py"),
        script_args=[args.model, args.split, "0", "1", *extra],
        flavor=args.flavor,
        env={
            "HF_HUB_DISABLE_XET": "1",
            **({"OCR_PROMPT": args.prompt} if args.prompt else {}),
            "OCR_REPO": os.environ.get("OCR_REPO", "reazulislam/elsinore-invoices-private"),
        },
        secrets={"HF_TOKEN": token},
        timeout="2h",
    )
    print("started", job.id)


if __name__ == "__main__":
    main()
