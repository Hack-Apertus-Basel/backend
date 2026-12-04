"""Stage 1 for every PDF: render, read the text layer, decode QR codes and run OCR.

Results are cached as JSON in data/cache/prepare/<id>.json, so later stages and reruns are cheap.
Run: uv run python -m invoice_triage.ingest.prepare data/train [--workers 3]
"""

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from invoice_triage.ingest.render import render_pages, text_layer
from invoice_triage.ocr.rapid import boxes_to_lines, ocr_page
from invoice_triage.qr.swiss import decode_all_qr, decode_qr_bill

CACHE = Path("data/cache/prepare")


def prepare(pdf_path: Path) -> dict:
    out_path = CACHE / f"{pdf_path.stem}.json"
    if out_path.exists():
        return json.loads(out_path.read_text(encoding="utf-8"))
    pages = render_pages(pdf_path)
    ocr = [ocr_page(p) for p in pages]
    result = {
        "id": pdf_path.stem,
        "n_pages": len(pages),
        "size": [list(p.size) for p in pages],
        "text_layer": text_layer(pdf_path),
        "qr_bill": decode_qr_bill(pages),
        "qr_all": decode_all_qr(pages),
        "ocr_boxes": ocr,
        "ocr_lines": [boxes_to_lines(b) for b in ocr],
    }
    CACHE.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result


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
