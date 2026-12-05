# /// script
# requires-python = ">=3.12"
# dependencies = ["torch", "torchvision", "transformers==5.26.0", "timm==1.0.31", "einops", "open_clip_torch",
#   "albumentations", "accelerate", "beautifulsoup4", "pypdfium2", "pillow", "huggingface_hub"]
# ///
"""Latency test: GLM-OCR and Nemotron Parse on ONE GPU, one after the other vs both at the same time.

    timing_job.py kind:id,kind:id,...     (OCR_REPO env: dataset with pdf/train/*.pdf)

Prints seconds per invoice for each mode and peak GPU memory. Writes nothing to the repo.
"""

import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pypdfium2 as pdfium
import torch
from huggingface_hub import hf_hub_download, snapshot_download
from transformers import AutoModel, AutoModelForImageTextToText, AutoProcessor, GenerationConfig

items = [x.split(":") for x in sys.argv[1].split(",")]
repo = os.environ["OCR_REPO"]
pdfs = {i: hf_hub_download(repo, f"pdf/train/{i}.pdf", repo_type="dataset") for _, i in items}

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
glm_proc = AutoProcessor.from_pretrained("zai-org/GLM-OCR", trust_remote_code=True)
glm = AutoModelForImageTextToText.from_pretrained(
    "zai-org/GLM-OCR", trust_remote_code=True, dtype=torch.bfloat16, device_map="cuda"
).eval()
print(f"loaded, gpu mem {torch.cuda.memory_allocated() / 2**30:.1f} GB", flush=True)


def nemotron(imgs):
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


def glm_read(imgs):
    out = []
    for img in imgs:
        msgs = [
            {
                "role": "user",
                "content": [{"type": "image"}, {"type": "text", "text": "Text Recognition:"}],
            }
        ]
        t = glm_proc.apply_chat_template(msgs, add_generation_prompt=True)
        inp = glm_proc(text=[t], images=[img], return_tensors="pt").to("cuda")
        with torch.no_grad():
            o = glm.generate(**inp, max_new_tokens=3000, do_sample=False)
        out.append(
            glm_proc.batch_decode(o[:, inp["input_ids"].shape[1] :], skip_special_tokens=True)[0]
        )
    return out


def pages(i):
    return [p.render(scale=150 / 72).to_pil().convert("RGB") for p in pdfium.PdfDocument(pdfs[i])]


nemotron(pages(items[0][1])[:1])
glm_read(pages(items[0][1])[:1])  # warm-up
pool = ThreadPoolExecutor(2)
rows = []
for k, i in items:
    imgs = pages(i)
    torch.cuda.synchronize()
    t = time.time()
    a = nemotron(imgs)
    torch.cuda.synchronize()
    t_nv = time.time() - t
    t = time.time()
    b = glm_read(imgs)
    torch.cuda.synchronize()
    t_glm = time.time() - t
    t = time.time()
    f1 = pool.submit(nemotron, imgs)
    f2 = pool.submit(glm_read, imgs)
    f1.result()
    f2.result()
    torch.cuda.synchronize()
    t_par = time.time() - t
    rows.append((k, len(imgs), t_nv, t_glm, t_par))
    print(
        f"{k:8s} {i} pages={len(imgs)} nemotron={t_nv:5.1f}s glm={t_glm:5.1f}s "
        f"one_after_other={t_nv + t_glm:5.1f}s side_by_side={t_par:5.1f}s chars nv={len(''.join(a))} glm={len(''.join(b))}",
        flush=True,
    )
print(f"peak gpu mem {torch.cuda.max_memory_allocated() / 2**30:.1f} GB")
for k in sorted({r[0] for r in rows}):
    r = [x for x in rows if x[0] == k]
    n = sum(x[1] for x in r)
    print(
        f"MEAN {k:8s} per page: nemotron {sum(x[2] for x in r) / n:.1f}s glm {sum(x[3] for x in r) / n:.1f}s "
        f"sequential {sum(x[2] + x[3] for x in r) / n:.1f}s side_by_side {sum(x[4] for x in r) / n:.1f}s"
    )
print("done")
