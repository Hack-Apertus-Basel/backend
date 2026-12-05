# /// script
# requires-python = ">=3.12"
# dependencies = ["openai", "pypdfium2", "pillow"]
# ///
"""Read invoice pages with a vision model hosted by Hugging Face Inference Providers; write the common JSON.

    HF_TOKEN=hf_... uv run scripts/ocr_models/hosted.py <model[:provider]> <split> [--limit N] [--ids a,b] [--workers 4] [--kind photo]
    e.g. Qwen/Qwen3-VL-8B-Instruct:parasail   google/gemma-4-26B-A4B-it   Qwen/Qwen3.6-35B-A3B

Output per invoice: data/derived/ocr/<model-slug>/<split>/<id>.json = {"id","engine","pages":[{"text","size"}]},
the same shape as scripts/ocr_models/job.py, so eval/ocr_bakeoff.py and run_multi.py take it unchanged.
The model only TRANSCRIBES; Apertus extracts and decides. Billed to the HF account behind HF_TOKEN (check the
provider's price first; images cost tokens). The token needs the Inference Providers permission. Resumable.
"""

import base64
import glob
import io
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pypdfium2 as pdfium
from kind import kind
from openai import OpenAI

BASE = os.environ.get("HF_ROUTER", "https://router.huggingface.co/v1")
PROMPT = (
    "Transcribe this invoice page exactly as printed, top to bottom, keeping table rows on one line each. "
    "Keep every digit, IBAN, reference, date, amount, umlaut and accent. Do not summarise, translate or add anything."
)


def slug(model: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", model.split(":")[0]).strip("-").lower()


def page_jpeg(page, dpi: int = 150) -> tuple[str, list[int]]:
    img = page.render(scale=dpi / 72).to_pil().convert("RGB")
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode(), list(img.size)


def read_page(client, model: str, b64: str) -> str:
    r = client.chat.completions.create(
        model=model,
        temperature=0,
        max_tokens=3000,
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    {"type": "text", "text": PROMPT},
                ],
            }
        ],
    )
    return r.choices[0].message.content or ""


def read_invoice(client, model: str, pdf_path: str) -> dict:
    pages = []
    for page in pdfium.PdfDocument(pdf_path):
        b64, size = page_jpeg(page)
        pages.append({"text": read_page(client, model, b64), "size": size})
    return {"id": os.path.basename(pdf_path)[:-4], "engine": model, "pages": pages}


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    model, split = args[0], args[1]
    opt = lambda k, d=None: sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d
    limit, only, workers = int(opt("--limit", 0)), opt("--ids"), int(opt("--workers", 4))
    out = f"data/derived/ocr/{slug(model)}/{split}"
    os.makedirs(out, exist_ok=True)
    pdfs = sorted(glob.glob(f"data/{split}/*.pdf"))
    if only:
        pdfs = [p for p in pdfs if os.path.basename(p)[:-4] in only.split(",")]
    if opt("--kind"):
        pdfs = [p for p in pdfs if kind(p) == opt("--kind")]
    pdfs = [p for p in pdfs if not os.path.exists(f"{out}/{os.path.basename(p)[:-4]}.json")]
    if limit:
        pdfs = pdfs[:limit]
    client = OpenAI(base_url=BASE, api_key=os.environ["HF_TOKEN"], timeout=300)

    def work(p: str) -> str:
        for attempt in range(4):  # a dropped connection must not kill the whole run
            try:
                d = read_invoice(client, model, p)
                break
            except Exception as e:  # noqa: BLE001
                print("retry", os.path.basename(p), attempt, type(e).__name__, flush=True)
                time.sleep(5 * (attempt + 1))
        else:
            return "FAILED " + os.path.basename(p)
        with open(f"{out}/{d['id']}.json", "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False)
        return d["id"]

    with ThreadPoolExecutor(workers) as pool:
        for i, done in enumerate(pool.map(work, pdfs), 1):
            print(f"{i}/{len(pdfs)} {done}", flush=True)


if __name__ == "__main__":
    main()
