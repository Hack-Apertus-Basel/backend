"""Stage 1 for every PDF: render, read the text layer, decode QR codes and run OCR.

Results are cached as JSON in data/cache/prepare/<id>.json, so later stages and reruns are cheap.
Run: uv run python -m invoice_triage.ingest.prepare data/train [--workers 3]
"""

import argparse
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from invoice_triage.cachefile import read_cache, write_cache
from invoice_triage.ingest.render import render_pages, text_layer
from invoice_triage.ocr.rapid import boxes_to_lines, ocr_page
from invoice_triage.qr.swiss import decode_all_qr, decode_qr_bill_with_attempt

CACHE = Path("data/cache/prepare")


def prepare(pdf_path: Path) -> dict:
    out_path = CACHE / f"{pdf_path.stem}.json"
    cached = read_cache(out_path)
    if cached is not None:
        return cached
    pages = render_pages(pdf_path)
    ocr = [ocr_page(p) for p in pages]
    qr_bill, qr_attempt = decode_qr_bill_with_attempt(pages, pdf_path)
    result = {
        "id": pdf_path.stem,
        "n_pages": len(pages),
        "size": [list(p.size) for p in pages],
        "text_layer": text_layer(pdf_path),
        "qr_bill": qr_bill,
        "qr_attempt": qr_attempt,  # which try decoded it, e.g. "page-200dpi" or "crop-p2-400dpi-clahe"
        "qr_all": decode_all_qr(pages),
        "ocr_boxes": ocr,
        "ocr_lines": [boxes_to_lines(b) for b in ocr],
    }
    write_cache(out_path, result)
    return result


NEMOTRON = Path("data/derived/nemotron_dl/nemotron")
_NV_TAG = re.compile(r"<[xy]_[0-9.]+>|<class_[A-Za-z-]+>")


def nemotron_text(doc_id: str) -> str | None:
    """NVIDIA Nemotron Parse markdown for one invoice (layout tags removed), if a GPU job produced it."""
    for path in NEMOTRON.glob(f"*/{doc_id}.json"):
        data = read_cache(path)
        if data:
            pages = [_NV_TAG.sub("", p["raw"]).strip() for p in data["pages"]]
            return "\n\n".join(f"--- page {i} ---\n{t}" for i, t in enumerate(pages, 1))
    return None


def _one(path: str) -> str:
    prepare(Path(path))
    return path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()
    pdfs = sorted(str(p) for p in Path(args.folder).glob("*.pdf"))
    with ProcessPoolExecutor(args.workers) as pool:
        for i, path in enumerate(pool.map(_one, pdfs), 1):
            if i % 25 == 0:
                print(f"{i}/{len(pdfs)} {path}", flush=True)


if __name__ == "__main__":
    main()
