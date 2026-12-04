"""Stage 1 for every PDF: render, read the text layer, decode QR codes and run OCR.

Results are cached as JSON in data/cache/prepare/<id>.json, so later stages and reruns are cheap.
Pages of a PDF without a text layer (scans, photos) are cleaned up first (ingest/preprocess.py);
what was applied is stored under "preprocess". A cache file of an older VERSION is rebuilt.
Run: uv run python -m invoice_triage.ingest.prepare data/train [--workers 3]
"""

import argparse
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from invoice_triage.cachefile import read_cache, write_cache
from invoice_triage.ingest.preprocess import preprocess, to_source_box
from invoice_triage.ingest.render import render_pages, text_layer
from invoice_triage.ocr.rapid import boxes_to_lines, ocr_page
from invoice_triage.qr.swiss import decode_all_qr, decode_qr_bill

CACHE = Path("data/cache/prepare")
VERSION = 2  # 2: scans and photos preprocessed before OCR/QR (issue #23)


def prepare(pdf_path: Path) -> dict:
    out_path = CACHE / f"{pdf_path.stem}.json"
    cached = read_cache(out_path)
    if cached is not None and cached.get("version") == VERSION:
        return cached
    rendered = render_pages(pdf_path)
    layer = text_layer(pdf_path)
    if layer:  # generated PDF: the render is clean, leave it exactly as it was
        pages, applied = rendered, None
    else:
        cleaned = [preprocess(p) for p in rendered]
        pages, applied = [p for p, _ in cleaned], [a for _, a in cleaned]
    ocr = [ocr_page(p) for p in pages]
    lines = [boxes_to_lines(b) for b in ocr]  # read on the cleaned page, where lines are level
    if applied:  # boxes go back onto the rendered page, which is what the UI shows
        ocr = [
            [
                {**b, "box": [round(v, 1) for v in to_source_box(b["box"], a["matrix"])]}
                for b in boxes
            ]
            for boxes, a in zip(ocr, applied)
        ]
    # the cleaned pages first; the raw render as a fallback, so a QR code is never lost
    qr_bill = decode_qr_bill(pages) or (decode_qr_bill(rendered) if applied else None)
    qr_all = list(
        dict.fromkeys(decode_all_qr(pages) + (decode_all_qr(rendered) if applied else []))
    )
    result = {
        "version": VERSION,
        "id": pdf_path.stem,
        "n_pages": len(rendered),
        "size": [list(p.size) for p in rendered],
        "text_layer": layer,
        "preprocess": applied,
        "qr_bill": qr_bill,
        "qr_all": qr_all,
        "ocr_boxes": ocr,
        "ocr_lines": lines,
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
