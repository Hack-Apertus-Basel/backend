"""Box-preserving OCR helpers (pure functions, no engine needed).

Reused from earlier 1001 AI Labs work (see docs/donor-provenance.md). The impure `ocr_page`
of the donor is NOT ported: the pipeline engine lives in ocr/rapid.py. `merge_lines` returns
line boxes (text, box, min score); ocr/rapid.py `boxes_to_lines` returns plain strings.

WHY THIS EXISTS
---------------
`ocr/local_ocr.py` (the donor) returns only ``(full_text, mean_confidence)``.
Both engines it drives already produce per-word/per-line geometry and it is
thrown away:

  * PaddleOCR returns ``[polygon, (text, score)]`` per line — the donor keeps
    only ``line[1]`` and discards ``line[0]``, the 4-point polygon.
  * Tesseract's ``image_to_data`` DICT carries ``left/top/width/height`` per
    token — the donor keeps only ``conf``.

A consuming pipeline that draws evidence boxes needs that geometry. So this
module re-exposes it in the shape that pipeline already speaks:

    <engine>(image) -> [ {"text": str, "box": [x0, y0, x1, y1], "score": float}, ... ]
    merge_lines(boxes) -> [ {"text": str, "box": [...], "score": float}, ... ]

Boxes are axis-aligned ``[x0, y0, x1, y1]`` in pixel coordinates of the page
image, origin top-left. ``score`` is 0..1.

DESIGN NOTE — why the parsers are pure functions
------------------------------------------------
``paddle_result_to_boxes`` and ``tesseract_data_to_boxes`` take the engine's
raw output as data and never call an engine. That is what makes them testable
on a machine with neither PaddleOCR nor Tesseract installed, which is the
normal case in CI. No function here touches an engine; engines live in ocr/rapid.py.

TERMINOLOGY
-----------
``score`` is the engine's own confidence in its own output. It is NOT an
accuracy measurement. Call it "engine confidence" in any user-visible string.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, TypedDict


class Box(TypedDict):
    text: str
    box: list[float]  # [x0, y0, x1, y1]
    score: float  # 0..1, engine confidence


# ─── pure parsers ────────────────────────────────────────────────────────────


def _polygon_to_bbox(polygon: Iterable[Iterable[float]]) -> list[float]:
    """4-point (or n-point) polygon -> axis-aligned [x0, y0, x1, y1]."""
    pts = [(float(p[0]), float(p[1])) for p in polygon]
    if not pts:
        raise ValueError("empty polygon")
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return [min(xs), min(ys), max(xs), max(ys)]


def paddle_result_to_boxes(result: Any) -> list[Box]:
    """Parse PaddleOCR's ``.ocr()`` return value into Boxes.

    Expected shape (PaddleOCR 2.x): ``[[ [polygon, (text, score)], ... ]]`` —
    one outer element per image. A falsy result, or a page with no detections,
    yields an empty list rather than raising: a blank page is not an error.
    """
    boxes: list[Box] = []
    if not result:
        return boxes
    for page in result:
        if not page:
            continue
        for line in page:
            try:
                polygon, (text, score) = line[0], line[1]
            except (IndexError, TypeError, ValueError):
                continue
            text = (text or "").strip()
            if not text:
                continue
            boxes.append(Box(text=text, box=_polygon_to_bbox(polygon), score=float(score)))
    return boxes


def tesseract_data_to_boxes(data: dict, *, min_confidence: float = 0.0) -> list[Box]:
    """Parse ``pytesseract.image_to_data(output_type=Output.DICT)`` into Boxes.

    Tesseract reports confidence as 0..100 and uses -1 for rows that carry no
    text (page/block/paragraph structure rows). Those are dropped. The score is
    normalised to 0..1 so it matches the PaddleOCR scale.
    """
    boxes: list[Box] = []
    n = len(data.get("text", []))
    for i in range(n):
        text = (data["text"][i] or "").strip()
        if not text:
            continue
        raw_conf = data["conf"][i]
        try:
            conf = float(raw_conf)
        except (TypeError, ValueError):
            continue
        if conf < 0:  # -1 => structural row, no text
            continue
        score = conf / 100.0
        if score < min_confidence:
            continue
        x, y = float(data["left"][i]), float(data["top"][i])
        w, h = float(data["width"][i]), float(data["height"][i])
        boxes.append(Box(text=text, box=[x, y, x + w, y + h], score=score))
    return boxes


# ─── grouping ────────────────────────────────────────────────────────────────


def merge_lines(boxes: list[Box], *, y_tolerance: float | None = None) -> list[Box]:
    """Group boxes that share a text line, left-to-right.

    Two boxes belong to the same line when their vertical centres are within
    ``y_tolerance`` pixels. When it is not given it defaults to 60% of the
    median box height, which adapts to the render scale instead of hard-coding
    a pixel figure (the donor renders at ``scale=3.0``, so a fixed tolerance
    would be wrong at any other scale).

    The merged box is the union of its parts; the merged score is the **minimum**
    of its parts, not the mean: a line is only as trustworthy as its worst word.
    """
    if not boxes:
        return []

    if y_tolerance is None:
        heights = sorted(b["box"][3] - b["box"][1] for b in boxes)
        median_h = heights[len(heights) // 2]
        y_tolerance = max(median_h * 0.6, 1.0)

    def centre_y(b: Box) -> float:
        return (b["box"][1] + b["box"][3]) / 2.0

    rows: list[list[Box]] = []
    for b in sorted(boxes, key=centre_y):
        placed = False
        for row in rows:
            if abs(centre_y(b) - centre_y(row[0])) <= y_tolerance:
                row.append(b)
                placed = True
                break
        if not placed:
            rows.append([b])

    lines: list[Box] = []
    for row in rows:
        row.sort(key=lambda b: b["box"][0])  # left to right
        lines.append(
            Box(
                text=" ".join(b["text"] for b in row),
                box=[
                    min(b["box"][0] for b in row),
                    min(b["box"][1] for b in row),
                    max(b["box"][2] for b in row),
                    max(b["box"][3] for b in row),
                ],
                score=min(b["score"] for b in row),
            )
        )
    lines.sort(key=lambda b: b["box"][1])  # top to bottom
    return lines


def mean_confidence(boxes: list[Box]) -> float:
    """Mean engine confidence over boxes, 0..1. Empty input -> 0.0.

    This reproduces the donor's aggregate so the two agree, but note the donor
    returned it on a 0..100 scale for Paddle and 0..100 for Tesseract. Here
    everything is 0..1.
    """
    if not boxes:
        return 0.0
    return sum(b["score"] for b in boxes) / len(boxes)


def boxes_to_text(boxes: list[Box]) -> str:
    """Reading-order plain text, so the guard and the parsers keep working."""
    return "\n".join(line["text"] for line in merge_lines(boxes))
