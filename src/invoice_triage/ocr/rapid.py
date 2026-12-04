"""Open-weights OCR on CPU: RapidOCR (PP-OCRv4 ONNX models shipped inside the pip wheel)."""

from functools import lru_cache

import numpy as np
from PIL import Image


@lru_cache(maxsize=1)
def _engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1)


def ocr_page(image: Image.Image) -> list[dict]:
    """Text boxes of one page: [{"text", "box": [x0, y0, x1, y1], "score"}], in reading order."""
    result, _ = _engine()(np.asarray(image.convert("RGB")))
    boxes = []
    for quad, text, score in result or []:
        xs = [p[0] for p in quad]
        ys = [p[1] for p in quad]
        boxes.append(
            {
                "text": text,
                "box": [min(xs), min(ys), max(xs), max(ys)],
                "score": float(score),
            }
        )
    return boxes


def boxes_to_lines(boxes: list[dict]) -> list[str]:
    """Group boxes into visual lines (same vertical band), left to right, so tables keep rows."""
    if not boxes:
        return []
    items = sorted(boxes, key=lambda b: ((b["box"][1] + b["box"][3]) / 2, b["box"][0]))
    lines, current, current_y, current_h = [], [], None, None
    for b in items:
        cy = (b["box"][1] + b["box"][3]) / 2
        h = b["box"][3] - b["box"][1]
        if current and abs(cy - current_y) <= 0.5 * max(current_h, h):
            current.append(b)
        else:
            if current:
                lines.append(current)
            current, current_y, current_h = [b], cy, h
    lines.append(current)
    return [
        "   ".join(x["text"] for x in sorted(line, key=lambda b: b["box"][0])) for line in lines
    ]
