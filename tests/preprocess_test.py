"""Scan/photo clean-up before OCR (issue #23): a synthetic invoice page, turned, tilted and photographed.

Each case must come back upright and level, and RapidOCR must then read every expected field.
The page is drawn here, so no real invoice is stored in git.
"""

import re

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from invoice_triage.ingest import prepare as prepare_mod
from invoice_triage.ingest.preprocess import clahe, low_contrast, preprocess, to_source_box
from invoice_triage.ocr.rapid import boxes_to_lines, ocr_page

EXPECTED = {
    "number": "RE-2024-0815",
    "iban": "CH93 0076 2011 6238 5295 7",
    "uid": "CHE-123.456.789",
    "total": "1'234.50",
    "issuer": "Muster Holzbau AG",
    "city": "3011 Bern",
}


def _page() -> Image.Image:
    """An A4 invoice at 150 DPI with the expected fields and some filler lines."""
    page = Image.new("RGB", (1240, 1754), "white")
    draw = ImageDraw.Draw(page)
    big, font = ImageFont.load_default(size=44), ImageFont.load_default(size=30)
    draw.text((120, 120), EXPECTED["issuer"], font=big, fill="black")
    draw.text((120, 190), f"Bahnhofstrasse 12, {EXPECTED['city']}", font=font, fill="black")
    draw.text((120, 240), f"UID {EXPECTED['uid']} MWST", font=font, fill="black")
    draw.text((120, 420), f"Rechnung Nr. {EXPECTED['number']}", font=big, fill="black")
    draw.text(
        (120, 490), "Rechnungsdatum 12.03.2024    Zahlbar bis 11.04.2024", font=font, fill="black"
    )
    for i, item in enumerate(
        ["Schreinerarbeiten Küche", "Montage vor Ort", "Material Eiche massiv"]
    ):
        draw.text((120, 620 + 60 * i), item, font=font, fill="black")
        draw.text((900, 620 + 60 * i), f"{300 + 111 * i}.00", font=font, fill="black")
    draw.line((120, 820, 1120, 820), fill="black", width=2)
    draw.text((120, 850), "Total CHF", font=big, fill="black")
    draw.text((860, 850), EXPECTED["total"], font=big, fill="black")
    draw.text((120, 1000), f"IBAN {EXPECTED['iban']}", font=font, fill="black")
    draw.text(
        (120, 1050), "Bitte überweisen Sie den Betrag innert 30 Tagen.", font=font, fill="black"
    )
    return page


def _photo(page: Image.Image) -> Image.Image:
    """The page photographed at an angle on a dark desk."""
    w, h = page.size
    frame_w, frame_h = 1500, 2000
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = np.float32([[170, 140], [1340, 190], [1390, 1880], [110, 1830]])
    matrix = cv2.getPerspectiveTransform(src, dst)
    photo = cv2.warpPerspective(
        np.asarray(page), matrix, (frame_w, frame_h), borderValue=(45, 40, 38)
    )
    return Image.fromarray(photo)


def _faded(page: Image.Image) -> Image.Image:
    """Low contrast: grey text on a grey page."""
    a = np.asarray(page).astype(np.float32)
    return Image.fromarray((150 + a * 0.35).astype(np.uint8))


def _norm(s: str) -> str:
    return re.sub(r"[\W_]+", "", s.casefold())


# name: (distortion, rotation preprocess() should apply, skew it should correct, warped?)
CASES = {
    "clean": (lambda p: p, 0, 0.0, False),
    "rot90": (lambda p: p.rotate(-90, expand=True), 270, 0.0, False),
    "rot180": (lambda p: p.rotate(180, expand=True), 180, 0.0, False),
    "rot270": (lambda p: p.rotate(90, expand=True), 90, 0.0, False),
    "skew+5": (lambda p: p.rotate(5, expand=True, fillcolor="white"), 0, -5.0, False),
    "skew-5": (lambda p: p.rotate(-5, expand=True, fillcolor="white"), 0, 5.0, False),
    "skew+2": (lambda p: p.rotate(2, expand=True, fillcolor="white"), 0, -2.0, False),
    "photo": (_photo, 0, None, True),
    "faded": (_faded, 0, 0.0, False),
}


@pytest.fixture(scope="module")
def page() -> Image.Image:
    return _page()


@pytest.mark.parametrize("case", CASES)
def test_page_is_upright_level_and_readable(page, case):
    distort, rotation, skew, warped = CASES[case]
    fixed, applied = preprocess(distort(page))
    assert applied["rotation"] == rotation
    assert applied["warped"] is warped
    if skew is not None:
        assert abs(applied["skew"] - skew) < 0.5
    text = _norm(" ".join(boxes_to_lines(ocr_page(fixed))))
    missing = [k for k, v in EXPECTED.items() if _norm(v) not in text]
    assert not missing, f"{case}: OCR missed {missing}"


def test_flatbed_scan_is_not_cropped(page):
    # a white page that fills the frame has no outline to find: nothing is warped or cut off
    fixed, applied = preprocess(page, use_clahe=False)
    assert not applied["warped"] and applied["matrix"] is None
    assert fixed.size == page.size


def test_boxes_map_back_to_the_rendered_page(page):
    turned = page.rotate(-90, expand=True)  # the page lies on its side
    _, applied = preprocess(turned, use_clahe=False)
    # a box near the top-left of the upright page is near the top-right of the turned render
    x0, y0, _, y1 = to_source_box([100, 100, 300, 150], applied["matrix"])
    assert x0 > turned.width - 200 and y0 > 90 and y1 < 310
    assert to_source_box([1, 2, 3, 4], None) == [1, 2, 3, 4]


def test_clahe_only_on_faded_pages(page):
    assert not low_contrast(np.asarray(page))
    assert low_contrast(np.asarray(_faded(page)))
    assert preprocess(page)[1]["clahe"] is False
    assert preprocess(_faded(page))[1]["clahe"] is True


def test_clahe_keeps_size_and_raises_contrast(page):
    faded = np.asarray(_faded(page))
    boosted = clahe(faded)
    assert boosted.shape == faded.shape
    assert boosted.std() > faded.std()


def _stub_prepare(monkeypatch, tmp_path, layer: str):
    image = _page()
    seen = {}
    monkeypatch.setattr(prepare_mod, "CACHE", tmp_path)
    monkeypatch.setattr(prepare_mod, "render_pages", lambda _: [image])
    monkeypatch.setattr(prepare_mod, "text_layer", lambda _: layer)
    monkeypatch.setattr(prepare_mod, "decode_qr_bill", lambda pages: None)
    monkeypatch.setattr(prepare_mod, "decode_all_qr", lambda pages: [])

    def fake_ocr(img):
        seen.setdefault("ocr", []).append(img)
        return [{"text": "Total", "box": [10.0, 10.0, 50.0, 20.0], "score": 0.9}]

    monkeypatch.setattr(prepare_mod, "ocr_page", fake_ocr)
    return image, seen


def test_generated_pdf_goes_to_ocr_untouched(monkeypatch, tmp_path):
    image, seen = _stub_prepare(monkeypatch, tmp_path, "Rechnung Nr. 1")

    def no_preprocess(_):
        raise AssertionError("a page with a text layer must not be preprocessed")

    monkeypatch.setattr(prepare_mod, "preprocess", no_preprocess)
    result = prepare_mod.prepare(tmp_path / "doc-x.pdf")
    assert seen["ocr"] == [image]  # the very same render object
    assert result["preprocess"] is None
    assert result["ocr_boxes"][0][0]["box"] == [10.0, 10.0, 50.0, 20.0]


def test_scan_is_preprocessed_and_recorded(monkeypatch, tmp_path):
    _stub_prepare(monkeypatch, tmp_path, "")
    result = prepare_mod.prepare(tmp_path / "doc-y.pdf")
    assert result["version"] == prepare_mod.VERSION
    (applied,) = result["preprocess"]
    assert set(applied) >= {"rotation", "skew", "warped", "clahe"}
    assert result["size"] == [[1240, 1754]]  # the rendered page, which the UI shows


def test_stale_cache_is_rebuilt(monkeypatch, tmp_path):
    _stub_prepare(monkeypatch, tmp_path, "")
    (tmp_path / "doc-z.json").write_text('{"id": "doc-z", "ocr_lines": []}', encoding="utf-8")
    result = prepare_mod.prepare(tmp_path / "doc-z.pdf")
    assert result["version"] == prepare_mod.VERSION and result["preprocess"]
