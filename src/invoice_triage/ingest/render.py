"""Render a PDF into page images and read its text layer, when it has one."""

from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image

DPI = 200


def render_pages(pdf_path: str | Path, dpi: int = DPI) -> list[Image.Image]:
    """Every page as an RGB image at the given resolution."""
    pdf = pdfium.PdfDocument(str(pdf_path))
    try:
        return [page.render(scale=dpi / 72).to_pil().convert("RGB") for page in pdf]
    finally:
        pdf.close()


def render_page(pdf_path: str | Path, index: int, dpi: int) -> Image.Image:
    """One page as an RGB image, for a second look at a higher resolution."""
    pdf = pdfium.PdfDocument(str(pdf_path))
    try:
        return pdf[index].render(scale=dpi / 72).to_pil().convert("RGB")
    finally:
        pdf.close()


def text_layer(pdf_path: str | Path) -> str:
    """The embedded text of a generated PDF; empty for scans and photos."""
    pdf = pdfium.PdfDocument(str(pdf_path))
    try:
        return "\n\f\n".join(page.get_textpage().get_text_range() for page in pdf).strip()
    finally:
        pdf.close()
