"""Redraw an invoice from its corrected data: a clean page with the lines, the VAT and a Swiss QR bill.

For a photo or a scan the original page is a picture of paper. Once the OCR reading has been checked and
corrected by a person, this module draws a new, clear invoice page from those values and a Swiss QR bill
payment part whose QR code is generated from the same values. `pdfa3.build` then wraps that page and the
Factur-X XML into one PDF/A-3 file.

Honest labelling: the page says it was reconstructed from extracted data and names the source file. The QR code
is generated here, it is not the original one; it is only drawn when the data make a valid Swiss QR bill
(CH or LI IBAN, matching reference type, amount, creditor address).

The page is a picture (drawn with Pillow, QR with zxing-cpp's writer): no new dependency and no unembedded
fonts, so PDF/A-3 stays valid. The text is not selectable; the data travel in the embedded XML.
"""

import io
import re
from pathlib import Path

import zxingcpp
from PIL import Image, ImageDraw, ImageFont

from invoice_triage.export.bexio import vat_bands
from invoice_triage.export.invoice import clean_iban, clean_ref, decimal
from invoice_triage.export.pain001 import mod10_ok, qr_iban, rf_ok
from invoice_triage.extract.lines import tax_bands

DPI = 200
PX = DPI / 25.4  # pixels per millimetre
W, H = round(210 * PX), round(297 * PX)
FONT_DIRS = (
    "/usr/share/fonts/truetype/dejavu",
    "/usr/share/fonts/dejavu",
    "/Library/Fonts",
    "/System/Library/Fonts/Supplemental",
    "C:/Windows/Fonts",
)
FONT_FILES = (("DejaVuSans", "DejaVuSans-Bold"), ("Arial", "Arial Bold"), ("arial", "arialbd"))
INK, MUTED, RULE = (20, 20, 20), (95, 95, 95), (170, 170, 170)


def mm(v: float) -> int:
    return round(v * PX)


def font(size_pt: float, bold: bool = False) -> ImageFont.ImageFont:
    px = max(8, round(size_pt * DPI / 72))
    for folder in FONT_DIRS:
        for regular, strong in FONT_FILES:
            path = Path(folder) / f"{strong if bold else regular}.ttf"
            if path.exists():
                return ImageFont.truetype(str(path), px)
    return ImageFont.load_default(px)


def money(v) -> str:
    d = decimal(v)
    return "-" if d is None else f"{d:,.2f}".replace(",", "'")


def qty(v) -> str:
    return f"{v:g}" if isinstance(v, int | float) else str(v or "")


def swiss_ref(ref: str) -> str:
    """QRR in blocks of five from the right, as printed on a payment part."""
    return " ".join([ref[:2], *(ref[i : i + 5] for i in range(2, len(ref), 5))])


def spc_payload(inv: dict, debtor: dict) -> tuple[str | None, str]:
    """(payload, why not). The Swiss Payments Code text, or None with the reason it cannot be one."""
    e = inv["extraction"]
    iss = e.get("issuer") or {}
    adr = iss.get("address") or {}
    pay = e.get("payment") or {}
    iban, ref = clean_iban(pay.get("iban")), clean_ref(pay.get("reference"))
    total = decimal(e.get("total"))
    if not iban[:2] in ("CH", "LI") or len(iban) != 21:
        return None, "no Swiss or Liechtenstein IBAN"
    if not iss.get("name") or not (adr.get("zip") and adr.get("city") and adr.get("country")):
        return None, "creditor name or address incomplete"
    if total is None or total <= 0 or e.get("currency") not in ("CHF", "EUR"):
        return None, "amount or currency missing"
    if qr_iban(iban):
        if not (re.fullmatch(r"\d{27}", ref) and mod10_ok(ref)):
            return None, "QR-IBAN needs a valid 27-digit QR reference"
        rtype = "QRR"
    elif rf_ok(ref):
        rtype = "SCOR"
    else:
        rtype, ref = "NON", ""
    lines = [
        "SPC",
        "0200",
        "1",
        iban,
        "S",
        iss["name"][:70],
        (adr.get("street") or "")[:70],
        (adr.get("house_number") or "")[:16],
        adr["zip"],
        adr["city"][:35],
        adr["country"],
        *[""] * 7,  # ultimate creditor, not used
        f"{total:.2f}",
        e["currency"],
        "S",
        debtor["name"][:70],
        debtor["street"][:70],
        debtor["house_number"][:16],
        debtor["zip"],
        debtor["city"][:35],
        debtor["country"],
        rtype,
        ref,
        f"Invoice {e.get('number') or ''}"[:140],
        "EPD",
    ]
    return "\n".join(lines), ""


def qr_image(payload: str, size_px: int) -> Image.Image:
    code = zxingcpp.create_barcode(payload, zxingcpp.BarcodeFormat.QRCode, ec_level="M")
    img = zxingcpp.write_barcode_to_image(code, scale=1, add_quiet_zones=False)
    small = Image.frombuffer("L", (img.shape[1], img.shape[0]), bytes(img)).convert("RGB")
    out = small.resize((size_px, size_px), Image.NEAREST)
    d, cross, arm = ImageDraw.Draw(out), mm(7), mm(7) // 6  # Swiss cross, 7 x 7 mm, centred
    x0 = (size_px - cross) // 2
    d.rectangle([x0, x0, x0 + cross, x0 + cross], fill="black", outline="white", width=mm(0.8))
    mid, half = x0 + cross // 2, cross // 2 - mm(1)
    d.rectangle([mid - arm // 2, mid - half, mid + arm // 2, mid + half], fill="white")
    d.rectangle([mid - half, mid - arm // 2, mid + half, mid + arm // 2], fill="white")
    return out


def bands(inv: dict, lines: dict | None) -> list[dict]:
    e = inv["extraction"]
    if lines and lines.get("lines") and lines.get("check", {}).get("ok"):
        return tax_bands(lines["lines"])
    return [
        {"rate": b["rate"], "net": b["net"], "vat": b["vat"]}
        for b in vat_bands(decimal(e.get("subtotal")), decimal(e.get("total")))
    ]


def render_page(inv: dict, debtor: dict, lines: dict | None = None) -> tuple[Image.Image, str]:
    """The reconstructed invoice page and a note on the QR bill ('' when it was drawn)."""
    e = inv["extraction"]
    iss = e.get("issuer") or {}
    adr = iss.get("address") or {}
    cur = e.get("currency") or ""
    page = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(page)
    left, right = mm(20), W - mm(20)

    def text(x, y, s, f, fill=INK, anchor="la"):
        d.text((x, y), str(s), font=f, fill=fill, anchor=anchor)

    # sender (left), invoice data (right)
    text(left, mm(18), iss.get("name") or "Supplier not identified", font(15, True))
    street = " ".join(x for x in (adr.get("street"), adr.get("house_number")) if x)
    town = " ".join(x for x in (adr.get("zip"), adr.get("city")) if x)
    y = mm(27)
    for row in (street, town, adr.get("country"), f"UID {iss['uid']}" if iss.get("uid") else ""):
        if row:
            text(left, y, row, font(9.5), MUTED)
            y += mm(4.6)
    text(right, mm(18), "Invoice", font(15, True), anchor="ra")
    for i, (label, value) in enumerate(
        (("Number", e.get("number")), ("Date", e.get("issued_on")), ("Due", e.get("due_on")))
    ):
        text(right, mm(27) + i * mm(4.8), f"{label}  {value or '-'}", font(9.5), anchor="ra")
    # bill-to
    text(left, mm(58), debtor["name"], font(10.5, True))
    text(left, mm(63.2), f"{debtor['street']} {debtor['house_number']}", font(10))
    text(left, mm(68), f"{debtor['zip']} {debtor['city']}", font(10))
    # line table
    top = mm(86)
    cols = {"desc": left, "qty": mm(112), "price": mm(140), "vat": mm(155), "net": right}
    for key, label in (
        ("desc", "Description"),
        ("qty", "Qty"),
        ("price", "Unit price"),
        ("vat", "VAT %"),
        ("net", "Net"),
    ):
        text(cols[key], top, label, font(9, True), MUTED, "ra" if key != "desc" else "la")
    d.line([left, top + mm(5.5), right, top + mm(5.5)], fill=RULE, width=2)
    y = top + mm(8)
    ok = bool(lines and lines.get("lines") and lines.get("check", {}).get("ok"))
    if ok:
        for ln in lines["lines"][:18]:
            desc = " ".join(x for x in (ln.get("code"), ln.get("description")) if x)
            text(cols["desc"], y, desc[:48], font(9.5))
            text(
                cols["qty"],
                y,
                f"{qty(ln.get('quantity'))} {ln.get('unit') or ''}".strip(),
                font(9.5),
                anchor="ra",
            )
            text(cols["price"], y, money(ln.get("unit_price")), font(9.5), anchor="ra")
            text(cols["vat"], y, qty(ln.get("vat_rate")), font(9.5), anchor="ra")
            text(cols["net"], y, money(ln.get("net_amount")), font(9.5), anchor="ra")
            y += mm(5.2)
        if len(lines["lines"]) > 18:
            text(
                cols["desc"],
                y,
                f"... {len(lines['lines']) - 18} more lines in the attached data",
                font(9),
                MUTED,
            )
            y += mm(5.2)
    else:
        text(
            cols["desc"],
            y,
            "Line items: see the original document (not reconciled).",
            font(9.5),
            MUTED,
        )
        y += mm(5.2)
    # VAT summary and totals
    y = max(y, top + mm(30)) + mm(4)
    d.line([mm(110), y, right, y], fill=RULE, width=2)
    y += mm(3)
    for b in bands(inv, lines):
        text(mm(112), y, f"VAT {qty(b['rate'])}% on {money(b['net'])}", font(9.5), MUTED)
        text(right, y, money(b["vat"]), font(9.5), anchor="ra")
        y += mm(4.8)
    for label, value, strong in (
        ("Net", e.get("subtotal"), False),
        ("Total", e.get("total"), True),
    ):
        text(mm(112), y, label, font(11 if strong else 10, strong))
        text(right, y, f"{cur} {money(value)}", font(11 if strong else 10, strong), anchor="ra")
        y += mm(5.6)
    text(
        left,
        mm(177),
        f"Reconstructed from extracted and corrected data (source file {inv.get('source_file') or inv['invoice_id']}). Not the original document.",
        font(8),
        MUTED,
    )
    corrected = inv.get("corrections") or []
    if corrected:
        text(left, mm(181.5), "Corrected by a person: " + ", ".join(corrected), font(8), MUTED)

    # payment part, 105 mm at the bottom
    slip = H - mm(105)
    for x in range(left, right, mm(3)):  # cut line
        d.line([x, slip, x + mm(1.5), slip], fill=RULE, width=2)
    payload, why = spc_payload(inv, debtor)
    pay = e.get("payment") or {}
    iban = clean_iban(pay.get("iban"))
    iban_txt = " ".join(iban[i : i + 4] for i in range(0, len(iban), 4))
    ref = clean_ref(pay.get("reference"))
    ref_txt = swiss_ref(ref) if re.fullmatch(r"\d{27}", ref) else ref

    def block(x, y0, small):
        f_t, f_v = font(6 if small else 8, True), font(8 if small else 10)
        yy = y0
        for title, value in (
            ("Account / Payable to", f"{iban_txt}\n{iss.get('name') or ''}\n{street}\n{town}"),
            ("Reference", ref_txt),
            (
                "Payable by",
                f"{debtor['name']}\n{debtor['street']} {debtor['house_number']}\n{debtor['zip']} {debtor['city']}",
            ),
        ):
            if not value.strip():
                continue
            text(x, yy, title, f_t)
            yy += mm(3.3 if small else 4)
            for row in value.split("\n"):
                if row.strip():
                    text(x, yy, row, f_v)
                    yy += mm(3.6 if small else 4.4)
            yy += mm(2)
        return yy

    d.line([mm(62), slip, mm(62), H], fill=RULE, width=2)
    text(mm(5), slip + mm(5), "Receipt", font(11, True))
    block(mm(5), slip + mm(13), True)
    text(mm(5), H - mm(22), "Currency", font(6, True))
    text(mm(5), H - mm(18.5), cur, font(8))
    text(mm(22), H - mm(22), "Amount", font(6, True))
    text(mm(22), H - mm(18.5), money(e.get("total")), font(8))
    text(mm(67), slip + mm(5), "Payment part", font(11, True))
    if payload:
        page.paste(qr_image(payload, mm(46)), (mm(67), slip + mm(17)))
    else:
        text(mm(67), slip + mm(17), "No Swiss QR code:", font(9, True), MUTED)
        text(mm(67), slip + mm(22), why, font(8.5), MUTED)
    text(mm(67), H - mm(22), "Currency", font(8, True))
    text(mm(67), H - mm(17.5), cur, font(10))
    text(mm(90), H - mm(22), "Amount", font(8, True))
    text(mm(90), H - mm(17.5), money(e.get("total")), font(10))
    block(mm(118), slip + mm(8), False)
    return page, why


def to_pdf(page: Image.Image) -> bytes:
    out = io.BytesIO()
    page.save(out, "PDF", resolution=DPI)
    return out.getvalue()


def reconstruct(inv: dict, debtor: dict, lines: dict | None = None) -> bytes:
    """Source PDF for `pdfa3.build`: the redrawn invoice with its Swiss QR bill."""
    return to_pdf(render_page(inv, debtor, lines)[0])
