"""Tests for the box-preserving OCR adapter.

These feed each engine's RAW OUTPUT SHAPE as data, so the whole file runs on a
machine with neither PaddleOCR nor Tesseract installed. Only `ocr_page` touches
an engine, and it is not exercised here.
"""

import pytest

from invoice_triage.ocr.boxes import (
    _polygon_to_bbox,
    boxes_to_text,
    mean_confidence,
    merge_lines,
    paddle_result_to_boxes,
    tesseract_data_to_boxes,
)

# ─── PaddleOCR shape: [[ [polygon, (text, score)], ... ]] ────────────────────

PADDLE_PAGE = [
    [
        [[[10, 10], [90, 10], [90, 30], [10, 30]], ("Bottmingen", 0.99)],
        [[[10, 40], [200, 40], [200, 60], [10, 60]], ("Isey SKYR AIR", 0.95)],
        [[[220, 42], [260, 42], [260, 58], [220, 58]], ("4.10", 0.87)],
    ]
]


def test_paddle_keeps_the_polygon_the_donor_discarded():
    boxes = paddle_result_to_boxes(PADDLE_PAGE)
    assert len(boxes) == 3
    assert boxes[0]["text"] == "Bottmingen"
    assert boxes[0]["box"] == [10, 10, 90, 30]
    assert boxes[0]["score"] == pytest.approx(0.99)


def test_paddle_empty_page_is_not_an_error():
    assert paddle_result_to_boxes(None) == []
    assert paddle_result_to_boxes([]) == []
    assert paddle_result_to_boxes([None]) == []
    assert paddle_result_to_boxes([[]]) == []


def test_paddle_skips_malformed_lines_without_losing_the_page():
    page = [[PADDLE_PAGE[0][0], ["nonsense"], PADDLE_PAGE[0][1]]]
    boxes = paddle_result_to_boxes(page)
    assert [b["text"] for b in boxes] == ["Bottmingen", "Isey SKYR AIR"]


def test_paddle_drops_whitespace_only_detections():
    page = [[[[[0, 0], [5, 0], [5, 5], [0, 5]], ("   ", 0.4)]]]
    assert paddle_result_to_boxes(page) == []


def test_polygon_to_bbox_handles_a_rotated_quad():
    # angle_cls can return a non-axis-aligned quad; the bbox is its extent.
    assert _polygon_to_bbox([[12, 10], [90, 14], [88, 32], [10, 28]]) == [10, 10, 90, 32]


# ─── Tesseract shape: image_to_data(output_type=DICT) ────────────────────────

TESS_DATA = {
    "text": ["", "Bottmingen", "Isey", "SKYR", "4.10", ""],
    "conf": ["-1", "96", "91", "88", "72", "-1"],
    "left": [0, 10, 10, 60, 220, 0],
    "top": [0, 10, 40, 40, 42, 0],
    "width": [0, 80, 40, 60, 40, 0],
    "height": [0, 20, 20, 20, 16, 0],
}


def test_tesseract_keeps_geometry_and_normalises_score_to_0_1():
    boxes = tesseract_data_to_boxes(TESS_DATA)
    assert [b["text"] for b in boxes] == ["Bottmingen", "Isey", "SKYR", "4.10"]
    assert boxes[0]["box"] == [10, 10, 90, 30]
    assert boxes[0]["score"] == pytest.approx(0.96)


def test_tesseract_drops_structural_rows_with_conf_minus_one():
    assert all(b["score"] >= 0 for b in tesseract_data_to_boxes(TESS_DATA))
    assert len(tesseract_data_to_boxes(TESS_DATA)) == 4


def test_tesseract_min_confidence_filters():
    boxes = tesseract_data_to_boxes(TESS_DATA, min_confidence=0.90)
    assert [b["text"] for b in boxes] == ["Bottmingen", "Isey"]


def test_both_engines_produce_the_same_box_shape():
    p = paddle_result_to_boxes(PADDLE_PAGE)[0]
    t = tesseract_data_to_boxes(TESS_DATA)[0]
    assert set(p) == set(t) == {"text", "box", "score"}
    assert p["box"] == t["box"]  # same word, same geometry, both engines


# ─── grouping ────────────────────────────────────────────────────────────────


def test_merge_lines_groups_by_row_and_orders_left_to_right():
    lines = merge_lines(tesseract_data_to_boxes(TESS_DATA))
    assert [l["text"] for l in lines] == ["Bottmingen", "Isey SKYR 4.10"]


def test_merged_line_box_is_the_union_of_its_parts():
    lines = merge_lines(tesseract_data_to_boxes(TESS_DATA))
    assert lines[1]["box"] == [10, 40, 260, 60]


def test_line_score_is_the_worst_word_not_the_average():
    # A line is only as trustworthy as its least certain word.
    lines = merge_lines(tesseract_data_to_boxes(TESS_DATA))
    assert lines[1]["score"] == pytest.approx(0.72)


def test_lines_are_ordered_top_to_bottom_regardless_of_input_order():
    boxes = list(reversed(tesseract_data_to_boxes(TESS_DATA)))
    lines = merge_lines(boxes)
    assert lines[0]["text"] == "Bottmingen"
    assert lines[0]["box"][1] < lines[1]["box"][1]


def test_y_tolerance_defaults_to_a_fraction_of_box_height_not_a_fixed_pixel():
    # The donor renders at scale=3.0; a hard-coded tolerance breaks at any
    # other scale. Scaling every coordinate must not change the grouping.
    base = tesseract_data_to_boxes(TESS_DATA)
    scaled = [
        {"text": b["text"], "score": b["score"], "box": [c * 4 for c in b["box"]]} for b in base
    ]
    assert [l["text"] for l in merge_lines(base)] == [l["text"] for l in merge_lines(scaled)]


def test_merge_lines_empty_input():
    assert merge_lines([]) == []


def test_boxes_to_text_gives_reading_order_for_the_guard():
    assert boxes_to_text(tesseract_data_to_boxes(TESS_DATA)) == "Bottmingen\nIsey SKYR 4.10"


def test_mean_confidence_matches_the_donor_aggregate_on_a_0_1_scale():
    boxes = paddle_result_to_boxes(PADDLE_PAGE)
    assert mean_confidence(boxes) == pytest.approx((0.99 + 0.95 + 0.87) / 3)


def test_mean_confidence_of_nothing_is_zero_not_a_crash():
    assert mean_confidence([]) == 0.0
