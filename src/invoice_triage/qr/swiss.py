"""Decode the Swiss QR bill (SPC payload) printed on a payment slip.

The QR payload is machine-written and exact, so it is a strong second source for IBAN,
amount, currency, reference and creditor. It can differ from the printed text on a tampered
invoice, which is itself a signal; the scored extraction always follows the printed text.
"""

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from invoice_triage.ingest.render import render_page

try:
    import zxingcpp
except ImportError:  # pragma: no cover - optional at import time
    zxingcpp = None


def parse_spc(payload: str) -> dict | None:
    """Parse a Swiss Payments Code payload (version 0200) into named fields."""
    lines = payload.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if len(lines) < 31 or lines[0].strip() != "SPC":
        return None

    def at(i: int) -> str | None:
        value = lines[i].strip() if i < len(lines) else ""
        return value or None

    amount = at(18)
    out = {
        "iban": at(3),
        "creditor": {
            "address_type": at(4),
            "name": at(5),
            "street": at(6),
            "house_number": at(7),
            "zip": at(8),
            "city": at(9),
            "country": at(10),
        },
        "amount": float(amount) if amount else None,
        "currency": at(19),
        "reference_type": at(27),
        "reference": at(28),
        "message": at(29),
    }
    if out["creditor"]["address_type"] == "K":  # combined address: line 1 / line 2
        out["creditor"]["street"] = None
        out["creditor"]["house_number"] = None
        out["creditor"]["zip"] = None
        out["creditor"]["city"] = None
        out["creditor"]["address_lines"] = [at(6), at(7)]
    return out


def decode_qr_bill(pages: list[Image.Image], pdf_path: str | Path | None = None) -> dict | None:
    """The first Swiss QR bill found on any page, parsed; None when there is none."""
    return decode_qr_bill_with_attempt(pages, pdf_path)[0]


def decode_qr_bill_with_attempt(
    pages: list[Image.Image], pdf_path: str | Path | None = None
) -> tuple[dict | None, str | None]:
    """The parsed QR bill and the name of the attempt that decoded it (None, None if none did).

    The first attempt is the plain 200 DPI page, as before. Only when it finds no valid SPC
    payload does the retry ladder run (see RETRY_DPIS and _variants).
    """
    if zxingcpp is None:
        return None, None
    for page in pages:
        parsed = _spc_from(zxingcpp.read_barcodes(page))
        if parsed:
            return parsed, "page-200dpi"
    return _retry(pages, pdf_path)


# --- retry ladder, only when the 200 DPI pass found nothing --------------------------------
# A QR bill sits in the payment part: the bottom 105 mm of an A4 page (297 mm), so the crop
# keeps the bottom 105/297 of the page plus a margin for scans that are shifted or skewed.
SLIP_FRACTION = 0.42
RETRY_DPIS = (300, 400)
ROTATIONS = (90, 180, 270)
_QR = zxingcpp.BarcodeFormat.QRCode if zxingcpp is not None else None


def _spc_from(results) -> dict | None:
    for result in results:
        if result.text.startswith("SPC"):
            parsed = parse_spc(result.text)
            if parsed:
                return parsed
    return None


def _read(gray: np.ndarray, **kw) -> dict | None:
    return _spc_from(zxingcpp.read_barcodes(gray, formats=_QR, **kw))


def _slip(gray: np.ndarray) -> np.ndarray:
    """The bottom part of the page, where the payment slip and its QR code are printed."""
    h = gray.shape[0]
    return gray[int(h * (1 - SLIP_FRACTION)) :, :]


def _clahe(gray: np.ndarray) -> np.ndarray:
    return cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8)).apply(gray)


def _otsu(gray: np.ndarray) -> np.ndarray:
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    return cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]


def _variants(gray: np.ndarray):
    """(name, image, zxing options) to try on one source image, cheapest first."""
    yield "gray", gray, {"binarizer": zxingcpp.Binarizer.GlobalHistogram}
    yield "denoise", gray, {"try_denoise": True}
    yield "clahe", _clahe(gray), {}
    yield "otsu", _otsu(gray), {}


def _sources(pages: list[Image.Image], pdf_path: str | Path | None):
    """(name, grayscale image): the 200 DPI pages, then each page again at 300 and 400 DPI.

    With the PDF, pages are re-rendered; without it (tests, images), they are upscaled.
    """
    grays = [np.asarray(p.convert("L")) for p in pages]
    for i, g in enumerate(grays):
        yield f"p{i + 1}-200dpi", g
    for dpi in RETRY_DPIS:
        for i, g in enumerate(grays):
            if pdf_path is not None:
                img = render_page(pdf_path, i, dpi)
                yield f"p{i + 1}-{dpi}dpi", np.asarray(img.convert("L"))
            else:
                f = dpi / 200
                yield (
                    f"p{i + 1}-{dpi}dpi",
                    cv2.resize(g, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC),
                )


def _retry(pages: list[Image.Image], pdf_path: str | Path | None) -> tuple[dict | None, str | None]:
    if not pages:
        return None, None
    sources = list(_sources(pages, pdf_path))
    for name, gray in sources:
        for region, img in (("crop", _slip(gray)), ("page", gray)):
            for vname, vimg, kw in _variants(img):
                parsed = _read(vimg, **kw)
                if parsed:
                    return parsed, f"{region}-{name}-{vname}"
    # Rotations: zxing already searches 90/180/270 for QR codes, so these mainly help the
    # finder on skewed crops; they are cheap on the crop only.
    for name, gray in sources:
        crop = _slip(gray)
        for angle in ROTATIONS:
            rotated = np.ascontiguousarray(np.rot90(crop, k=angle // 90))
            parsed = _read(_clahe(rotated))
            if parsed:
                return parsed, f"crop-{name}-rot{angle}-clahe"
    return None, None


def decode_all_qr(pages: list[Image.Image]) -> list[str]:
    """Every QR payload on the pages (EU payment codes, links), for the extractor's context."""
    if zxingcpp is None:
        return []
    return [r.text for p in pages for r in zxingcpp.read_barcodes(p) if r.text]
