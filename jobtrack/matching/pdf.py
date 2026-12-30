"""Extract text locally from an uploaded PDF while retaining page numbers."""

from dataclasses import dataclass

import pymupdf


MAX_PDF_MB = 10
MAX_PDF_PAGES = 25
MAX_CV_CHARS = 50_000


class CVReadError(ValueError):
    """The uploaded CV could not be read as a text-based PDF."""


@dataclass(frozen=True)
class CVPage:
    number: int
    text: str


def extract_cv(content: bytes) -> tuple[CVPage, ...]:
    if len(content) > MAX_PDF_MB * 1024 * 1024:
        raise CVReadError(f"Upload a PDF of {MAX_PDF_MB} MB or less.")
    pages: list[CVPage] = []
    characters = 0
    try:
        with pymupdf.open(stream=content, filetype="pdf") as document:
            if not document.is_pdf:
                raise CVReadError("Upload a valid PDF file.")
            if document.needs_pass:
                raise CVReadError("Upload a password-free copy of your CV.")
            if document.page_count > MAX_PDF_PAGES:
                raise CVReadError(f"Upload a PDF with {MAX_PDF_PAGES} pages or fewer.")
            for number, page in enumerate(document, start=1):
                text = page.get_text(sort=True).strip()
                characters += len(text)
                if characters > MAX_CV_CHARS:
                    raise CVReadError(f"Use a CV with {MAX_CV_CHARS:,} characters or fewer.")
                if text:
                    pages.append(CVPage(number, text))
    except (pymupdf.FileDataError, RuntimeError) as exc:
        raise CVReadError("Could not read the PDF. Try exporting your CV as a new PDF.") from exc
    if not pages:
        raise CVReadError("No selectable text was found. Upload a text-based PDF or run OCR first.")
    return tuple(pages)
