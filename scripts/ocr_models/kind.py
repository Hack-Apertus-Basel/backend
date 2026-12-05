"""Invoice kind from the PDF alone: digital (text layer), photo (WhatsApp/phone image, 4:3 page), scan (A4 image)."""

import pypdfium2 as pdfium


def kind(pdf_path: str) -> str:
    page = pdfium.PdfDocument(pdf_path)[0]
    w, h = page.get_size()
    if len(page.get_textpage().get_text_range().strip()) > 50:
        return "digital"
    return "photo" if h / w < 1.38 else "scan"
