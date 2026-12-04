# /// script
# requires-python = ">=3.12"
# dependencies = ["torch", "torchvision", "transformers==5.26.0", "timm==1.0.31", "einops", "open_clip_torch",
#   "albumentations", "accelerate", "beautifulsoup4", "pypdfium2", "pillow", "huggingface_hub"]
# ///
"""Run NVIDIA Nemotron Parse 2.0 over every invoice page; write one JSON per invoice to the dataset repo.

Resumable: an invoice whose JSON is already in the dataset with all its pages is skipped, so a restarted job
continues where the last one stopped. Only complete invoices are uploaded, every 2 batches (about 7 minutes).
Launch with scripts/nemotron/launch.py.
"""

import glob
import json
import os
import sys
import time

import pypdfium2 as pdfium
import torch
from huggingface_hub import HfApi, snapshot_download
from transformers import AutoModel, AutoProcessor, GenerationConfig

REPO = "reazulislam/elsinore-invoices-private"
split = sys.argv[1] if len(sys.argv) > 1 else "train"
shard, n_shards = (int(sys.argv[2]), int(sys.argv[3])) if len(sys.argv) > 3 else (0, 1)
local = snapshot_download(
    REPO, repo_type="dataset", allow_patterns=[f"pdf/{split}/*.pdf", f"nemotron/{split}/*.json"]
)
done = {}
for p in glob.glob(f"{local}/nemotron/{split}/*.json"):
    with open(p, encoding="utf-8") as fh:
        done[os.path.basename(p)[:-5]] = len(json.load(fh)["pages"])
mpath = snapshot_download("nvidia/NVIDIA-Nemotron-Parse-2.0")
sys.path.insert(0, mpath)
model = (
    AutoModel.from_pretrained(mpath, trust_remote_code=True, dtype=torch.bfloat16).to("cuda").eval()
)
proc = AutoProcessor.from_pretrained(mpath, trust_remote_code=True)
gc = GenerationConfig.from_pretrained(mpath, trust_remote_code=True)
gc.max_new_tokens = 2500
PROMPT = "</s><s><output_markdown><predict_no_text_in_pic>"
out_dir = f"/tmp/out/nemotron/{split}"
os.makedirs(out_dir, exist_ok=True)
pdfs = sorted(glob.glob(f"{local}/pdf/{split}/*.pdf"))[shard::n_shards]
pages, n_pages = [], {}
for f in pdfs:
    doc_id = os.path.basename(f)[:-4]
    pdf = pdfium.PdfDocument(f)
    if done.get(doc_id) == len(pdf):
        continue
    n_pages[doc_id] = len(pdf)
    for i, p in enumerate(pdf):
        pages.append((doc_id, i, p.render(scale=150 / 72).to_pil().convert("RGB")))
print("pages", len(pages), flush=True)
results = {}
B = int(os.environ.get("NV_BATCH", "12"))  # lower it if a job runs out of GPU memory
t0 = time.time()
api = HfApi()
for s in range(0, len(pages), B):
    batch = pages[s : s + B]
    inp = proc(
        images=[b[2] for b in batch],
        text=[PROMPT] * len(batch),
        return_tensors="pt",
        add_special_tokens=False,
    ).to("cuda")
    with torch.no_grad():
        out = model.generate(**inp, generation_config=gc)
    texts = proc.batch_decode(out, skip_special_tokens=True)
    for (doc_id, i, img), txt in zip(batch, texts):
        results.setdefault(doc_id, {})[i] = {"raw": txt, "size": img.size}
    print(f"{s + len(batch)}/{len(pages)} {time.time() - t0:.0f}s", flush=True)
    if (s // B) % 2 == 1 or s + B >= len(pages):
        complete = [d for d, pg in results.items() if len(pg) == n_pages[d]]
        for doc_id in complete:
            pg = results.pop(doc_id)
            with open(f"{out_dir}/{doc_id}.json", "w", encoding="utf-8") as fh:
                json.dump(
                    {"id": doc_id, "pages": [pg[k] for k in sorted(pg)]}, fh, ensure_ascii=False
                )
        if complete:
            for attempt in range(5):
                try:
                    api.upload_folder(
                        repo_id=REPO,
                        repo_type="dataset",
                        folder_path="/tmp/out",
                        path_in_repo=".",
                        allow_patterns=[f"nemotron/{split}/*.json"],
                        commit_message=f"nemotron {split} shard {shard}",
                    )
                    break
                except Exception as e:  # noqa: BLE001 - a busy repo must not kill a paid GPU job
                    print("upload retry", attempt, e, flush=True)
                    time.sleep(20 * (attempt + 1))
print("done", flush=True)
