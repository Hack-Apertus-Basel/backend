# /// script
# requires-python = ">=3.12"
# dependencies = ["torch", "torchvision", "transformers==5.26.0", "timm==1.0.31", "einops", "open_clip_torch",
#   "albumentations", "accelerate", "beautifulsoup4", "pypdfium2", "pillow", "huggingface_hub"]
# ///
"""Wrapper latency test: readers (GLM-OCR 0.9B, Nanonets-OCR2-3B) + parser (Nemotron Parse 2.0) + guard (ProtectAI DeBERTa-v3 prompt-injection v2, Apache-2.0),
ALL loaded on ONE GPU at once and kept loaded. Invoices are processed grouped by kind (photo, scan, digital).
Per invoice: render -> both readers and the parser at the same time -> guard on all readings.

    wrapper_job.py kind:id,kind:id,...     (OCR_REPO env: dataset with pdf/train/*.pdf)

Prints per-invoice and per-kind timings, guard scores and peak GPU memory. Writes nothing to the repo.
The guard score is a review flag only, never a decision.
"""

import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pypdfium2 as pdfium
import torch
from huggingface_hub import hf_hub_download, snapshot_download
from transformers import (
    AutoModel,
    AutoModelForImageTextToText,
    AutoProcessor,
    GenerationConfig,
    pipeline,
)

items = sorted(
    (x.split(":") for x in sys.argv[1].split(",")),
    key=lambda x: ["photo", "scan", "digital"].index(x[0]),
)
repo = os.environ["OCR_REPO"]
pdfs = {i: hf_hub_download(repo, f"pdf/train/{i}.pdf", repo_type="dataset") for _, i in items}
READ_PROMPT = (
    "Transcribe this invoice page exactly as printed, top to bottom, keeping table rows on one line each. "
    "Keep every digit, IBAN, reference, date and amount. Do not summarise, translate or add anything."
)

t = time.time()
np_path = snapshot_download("nvidia/NVIDIA-Nemotron-Parse-2.0")
sys.path.insert(0, np_path)
nv = (
    AutoModel.from_pretrained(np_path, trust_remote_code=True, dtype=torch.bfloat16)
    .to("cuda")
    .eval()
)
nv_proc = AutoProcessor.from_pretrained(np_path, trust_remote_code=True)
gc = GenerationConfig.from_pretrained(np_path, trust_remote_code=True)
gc.max_new_tokens = 2500
m1 = torch.cuda.memory_allocated() / 2**30
glm_proc = AutoProcessor.from_pretrained("zai-org/GLM-OCR", trust_remote_code=True)
glm = AutoModelForImageTextToText.from_pretrained(
    "zai-org/GLM-OCR", trust_remote_code=True, dtype=torch.bfloat16, device_map="cuda"
).eval()
m2 = torch.cuda.memory_allocated() / 2**30
nn_proc = AutoProcessor.from_pretrained("nanonets/Nanonets-OCR2-3B", trust_remote_code=True)
nn = AutoModelForImageTextToText.from_pretrained(
    "nanonets/Nanonets-OCR2-3B", trust_remote_code=True, dtype=torch.bfloat16, device_map="cuda"
).eval()
m25 = torch.cuda.memory_allocated() / 2**30
try:
    guard = pipeline(
        "text-classification",
        model="protectai/deberta-v3-base-prompt-injection-v2",
        revision="90c9989b1a342275dd0d1a95aad283c04e075671",
        device=0,
    )
except Exception as e:  # noqa: BLE001
    print("GUARD NOT LOADED:", repr(e)[:200], flush=True)
    guard = None
m3 = torch.cuda.memory_allocated() / 2**30
print(
    f"all loaded in {time.time() - t:.0f}s | GPU GB: nemotron {m1:.1f}, +glm {m2 - m1:.1f}, +nanonets {m25 - m2:.1f}, +guard {m3 - m25:.2f}, total {m3:.1f}",
    flush=True,
)


def parse(imgs):
    inp = nv_proc(
        images=imgs,
        text=["</s><s><output_markdown><predict_no_text_in_pic>"] * len(imgs),
        return_tensors="pt",
        add_special_tokens=False,
    ).to("cuda")
    with torch.no_grad():
        return nv_proc.batch_decode(
            nv.generate(**inp, generation_config=gc), skip_special_tokens=True
        )


def _read(proc, model, imgs):
    out = []
    for img in imgs:
        msgs = [
            {"role": "user", "content": [{"type": "image"}, {"type": "text", "text": READ_PROMPT}]}
        ]
        txt = proc.apply_chat_template(msgs, add_generation_prompt=True)
        inp = proc(text=[txt], images=[img], return_tensors="pt").to("cuda")
        with torch.no_grad():
            o = model.generate(**inp, max_new_tokens=3000, do_sample=False)
        out.append(
            proc.batch_decode(o[:, inp["input_ids"].shape[1] :], skip_special_tokens=True)[0]
        )
    return out


def read(imgs):
    return _read(glm_proc, glm, imgs)


def read_nn(imgs):
    return _read(nn_proc, nn, imgs)


def check(texts):
    if guard is None:
        return None
    chunks = [t[i : i + 1000] for t in texts for i in range(0, len(t), 1000)] or [
        ""
    ]  # stays under 512 tokens
    res = guard(chunks, truncation=True, max_length=512)
    bad = ("LABEL_1", "MALICIOUS", "INJECTION", "JAILBREAK", "UNSAFE")
    return max(r["score"] if r["label"].upper() in bad else 1 - r["score"] for r in res)


def render(i):
    return [p.render(scale=150 / 72).to_pil().convert("RGB") for p in pdfium.PdfDocument(pdfs[i])]


w = render(items[0][1])[:1]
parse(w)
read(w)
read_nn(w)
check(["warm up"])  # warm-up, not timed
pool, rows = ThreadPoolExecutor(3), []
for k, i in items:
    T = time.time()
    t = time.time()
    imgs = render(i)
    t_r = time.time() - t
    t = time.time()
    fp, fr, fn = pool.submit(parse, imgs), pool.submit(read, imgs), pool.submit(read_nn, imgs)
    nv_txt, glm_txt = fp.result(), fr.result()
    torch.cuda.synchronize()
    t_two = time.time() - t
    nn_txt = fn.result()
    torch.cuda.synchronize()
    t_rp = time.time() - t
    t = time.time()
    g = check(nv_txt + glm_txt + nn_txt)
    t_g = time.time() - t
    tot = time.time() - T
    rows.append((k, len(imgs), t_r, t_rp, t_g, tot, t_two))
    print(
        f"{k:8s} {i} pages={len(imgs)} render={t_r:4.1f}s glm+nemotron={t_two:5.1f}s all3={t_rp:5.1f}s guard={t_g:4.2f}s "
        f"TOTAL={tot:5.1f}s guard_score={g if g is None else round(g, 3)} chars glm={len(''.join(glm_txt))} nanonets={len(''.join(nn_txt))} nv={len(''.join(nv_txt))}",
        flush=True,
    )
print(
    f"peak GPU {torch.cuda.max_memory_allocated() / 2**30:.1f} GB of {torch.cuda.get_device_properties(0).total_memory / 2**30:.0f}"
)
for k in ["photo", "scan", "digital"]:
    r = [x for x in rows if x[0] == k]
    if r:
        n, m = sum(x[1] for x in r), len(r)
        print(
            f"MEAN {k:8s} {m} invoices {n} pages | per invoice {sum(x[5] for x in r) / m:5.1f}s | per page {sum(x[5] for x in r) / n:5.1f}s "
            f"(glm+nemotron {sum(x[6] for x in r) / n:.1f}s, all 3 readers {sum(x[3] for x in r) / n:.1f}s, guard {sum(x[4] for x in r) / n:.2f}s)"
        )
print("done")
