# /// script
# requires-python = ">=3.12"
# dependencies = ["torch", "torchvision", "transformers", "accelerate", "pypdfium2", "pillow", "huggingface_hub"]
# ///
"""Run ONE vision OCR model over invoice pages on a Hugging Face GPU; write the same JSON for every model.

    <model> <split> <shard> <n_shards> [--limit N] [--ids a,b,c] [--kind photo|scan|digital]

Output per invoice (dataset repo, ocr/<model-slug>/<split>/<id>.json):
    {"id", "engine": <model id>, "pages": [{"text": <transcription>, "size": [w, h]}]}
The text is a TRANSCRIPTION only. Apertus extracts and decides; this model never answers the questions.

UNTESTED: written from the common transformers chat-template interface. Check the model card (some models
need trust_remote_code or their own processor call) and run `--limit 2` first: it costs minutes, not credits.
Resumable like scripts/nemotron/job.py: invoices already in the repo are skipped.
"""

import glob
import json
import os
import re
import sys
import time

import pypdfium2 as pdfium
import torch
from huggingface_hub import HfApi, snapshot_download
from transformers import AutoModelForImageTextToText, AutoProcessor


def kind(pdf_path: str) -> str:
    """digital (text layer) | photo (WhatsApp/phone image, 4:3 page) | scan (A4 image). Same rule as kind.py:
    inlined because a Hugging Face job uploads this one file only."""
    page = pdfium.PdfDocument(pdf_path)[0]
    w, h = page.get_size()
    if len(page.get_textpage().get_text_range().strip()) > 50:
        return "digital"
    return "photo" if h / w < 1.38 else "scan"


REPO = os.environ.get("OCR_REPO", "reazulislam/elsinore-invoices-private")
PROMPT = (
    "Transcribe this invoice page exactly as printed, top to bottom, keeping table rows on one line each. "
    "Keep every digit, IBAN, reference, date and amount. Do not summarise, translate or add anything."
)
args = [a for a in sys.argv[1:] if not a.startswith("--")]
model_id, split = args[0], args[1]
shard, n_shards = int(args[2]), int(args[3])
limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else 0
only = sys.argv[sys.argv.index("--ids") + 1].split(",") if "--ids" in sys.argv else None
slug = re.sub(r"[^A-Za-z0-9]+", "-", model_id).strip("-").lower()

LOCAL = (
    os.environ.get("OCR_LOCAL") == "1"
)  # run on this machine: PDFs from data/<split>, output data/derived/ocr
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
if LOCAL:
    local, PDF_GLOB = ".", f"data/{split}/*.pdf"
    OUT_ROOT = "data/derived/ocr"
else:
    local = snapshot_download(
        REPO,
        repo_type="dataset",
        allow_patterns=[f"pdf/{split}/*.pdf", f"ocr/{slug}/{split}/*.json"],
    )
    PDF_GLOB, OUT_ROOT = f"{local}/pdf/{split}/*.pdf", "/tmp/out/ocr"
done = {os.path.basename(p)[:-5] for p in glob.glob(f"{local}/ocr/{slug}/{split}/*.json")}
if LOCAL:
    done = {os.path.basename(p)[:-5] for p in glob.glob(f"{OUT_ROOT}/{slug}/{split}/*.json")}
proc = AutoProcessor.from_pretrained(model_id, trust_remote_code=True)
model = AutoModelForImageTextToText.from_pretrained(
    model_id,
    trust_remote_code=True,
    dtype=torch.bfloat16 if DEVICE == "cuda" else torch.float32,
    device_map=DEVICE,
).eval()
out_dir = f"{OUT_ROOT}/{slug}/{split}"
os.makedirs(out_dir, exist_ok=True)
pdfs = sorted(glob.glob(PDF_GLOB))[shard::n_shards]
if only:
    pdfs = [p for p in pdfs if os.path.basename(p)[:-4] in only]
if (
    "--kind" in sys.argv
):  # photo | scan | digital: e.g. a phone-photo specialist only on the WhatsApp images
    want = sys.argv[sys.argv.index("--kind") + 1]
    pdfs = [p for p in pdfs if kind(p) == want]
pdfs = [p for p in pdfs if os.path.basename(p)[:-4] not in done]
if limit:
    pdfs = pdfs[:limit]
api, t0 = HfApi(), time.time()


def read(img) -> str:
    msgs = [{"role": "user", "content": [{"type": "image"}, {"type": "text", "text": PROMPT}]}]
    text = proc.apply_chat_template(msgs, add_generation_prompt=True)
    inp = proc(text=[text], images=[img], return_tensors="pt").to(DEVICE)
    with torch.no_grad():
        out = model.generate(**inp, max_new_tokens=3000, do_sample=False)
    return proc.batch_decode(out[:, inp["input_ids"].shape[1] :], skip_special_tokens=True)[0]


for n, f in enumerate(pdfs, 1):
    doc_id = os.path.basename(f)[:-4]
    pages = []
    for p in pdfium.PdfDocument(f):
        img = p.render(scale=150 / 72).to_pil().convert("RGB")
        pages.append({"text": read(img), "size": list(img.size)})
    with open(f"{out_dir}/{doc_id}.json", "w", encoding="utf-8") as fh:
        json.dump({"id": doc_id, "engine": model_id, "pages": pages}, fh, ensure_ascii=False)
    print(f"{n}/{len(pdfs)} {time.time() - t0:.0f}s", flush=True)
    if not LOCAL and (n % 10 == 0 or n == len(pdfs)):
        for attempt in range(5):
            try:
                api.upload_folder(
                    repo_id=REPO,
                    repo_type="dataset",
                    folder_path="/tmp/out",
                    path_in_repo=".",
                    allow_patterns=[f"ocr/{slug}/{split}/*.json"],
                    commit_message=f"ocr {slug} {split} {shard}",
                )
                break
            except Exception as e:  # noqa: BLE001 - a busy repo must not kill a paid GPU job
                print("upload retry", attempt, e, flush=True)
                time.sleep(20 * (attempt + 1))
print("done", flush=True)
