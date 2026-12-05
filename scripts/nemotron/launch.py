# /// script
# requires-python = ">=3.12"
# dependencies = ["huggingface_hub>=1.0", "python-dotenv"]
# ///
"""Start (or restart) the NVIDIA Nemotron Parse jobs on Hugging Face GPUs. Safe to run again at any time:
each job skips invoices already in the dataset, so it only pays for what is missing.

    python -m uv run scripts/nemotron/launch.py            # train (4 jobs) and test (2 jobs)
    python -m uv run scripts/nemotron/launch.py --status   # pages done per split and running jobs, no launch
    python -m uv run scripts/nemotron/launch.py --download # fetch the results into data/derived/nemotron_dl/

Needs HF_TOKEN in backend/.env. a10g-small costs $1 per GPU hour per job.
"""

import argparse
import os
from pathlib import Path

from dotenv import load_dotenv
from huggingface_hub import HfApi, snapshot_download

REPO = "reazulislam/elsinore-invoices-private"
SHARDS = {"train": 4, "test": 2}
TOTAL = {"train": 400, "test": 200}
HERE = Path(__file__).resolve().parent


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--split", choices=list(SHARDS), action="append")
    ap.add_argument("--shard", type=int, action="append", help="only these shard numbers")
    ap.add_argument(
        "--batch", type=int, default=12, help="pages per GPU batch (6 if out of memory)"
    )
    args = ap.parse_args()
    load_dotenv(HERE.parents[1] / ".env")
    token = os.environ.get("HF_TOKEN")
    if not token:
        raise SystemExit(
            "HF_TOKEN is missing: add HF_TOKEN=hf_... to backend/.env (the dataset is private)."
        )
    api = HfApi(token=token)
    if args.download:
        snapshot_download(
            REPO,
            repo_type="dataset",
            allow_patterns=["nemotron/*/*.json"],
            local_dir=HERE.parents[1] / "data" / "derived" / "nemotron_dl",
            token=token,
        )
        print("downloaded to data/derived/nemotron_dl/")
        return
    files = api.list_repo_files(REPO, repo_type="dataset")
    running = [j for j in api.list_jobs() if j.status.stage in ("RUNNING", "SCHEDULING")]
    for split in SHARDS:
        n = sum(f.startswith(f"nemotron/{split}/") for f in files)
        print(f"{split}: {n}/{TOTAL[split]} invoices done")
    print(f"jobs running or waiting: {len(running)}")
    if args.status:
        return
    if running:
        print("Jobs are still running; not starting more. Cancel them first or wait.")
        return
    for split in args.split or list(SHARDS):
        n = sum(f.startswith(f"nemotron/{split}/") for f in files)
        if n >= TOTAL[split]:
            continue
        for shard in args.shard or range(SHARDS[split]):
            job = api.run_uv_job(
                str(HERE / "job.py"),
                script_args=[split, str(shard), str(SHARDS[split])],
                flavor="a10g-small",
                env={"HF_HUB_DISABLE_XET": "1", "NV_BATCH": str(args.batch)},
                secrets={"HF_TOKEN": token},
                timeout="3h",
            )
            print(f"started {split} shard {shard}: {job.id}")


if __name__ == "__main__":
    main()
