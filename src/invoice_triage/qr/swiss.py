"""Decode the Swiss QR bill (SPC payload) printed on a payment slip.

The QR payload is machine-written and exact, so it is a strong second source for IBAN,
amount, currency, reference and creditor. It can differ from the printed text on a tampered
invoice, which is itself a signal; the scored extraction always follows the printed text.
"""

from PIL import Image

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


def decode_qr_bill(pages: list[Image.Image]) -> dict | None:
    """The first Swiss QR bill found on any page, parsed; None when there is none."""
    if zxingcpp is None:
        return None
    for page in pages:
        for result in zxingcpp.read_barcodes(page):
            if result.text.startswith("SPC"):
                parsed = parse_spc(result.text)
                if parsed:
                    return parsed
    return None


def decode_all_qr(pages: list[Image.Image]) -> list[str]:
    """Every QR payload on the pages (EU payment codes, links), for the extractor's context."""
    if zxingcpp is None:
        return []
    return [r.text for p in pages for r in zxingcpp.read_barcodes(p) if r.text]
