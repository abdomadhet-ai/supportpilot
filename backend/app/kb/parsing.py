"""Turn an uploaded file into plain text."""

import io
from pathlib import PurePath

from app.channels.email import html_to_text

MAX_FILE_BYTES = 10 * 1024 * 1024

SUPPORTED = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".html": "text/html",
    ".htm": "text/html",
    ".txt": "text/plain",
}


class UnsupportedFile(ValueError):
    pass


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1256"):  # cp1256: older Arabic Windows files
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise UnsupportedFile("text file is not UTF-8, UTF-16 or Windows-1256")


def extract_text(filename: str, data: bytes) -> tuple[str, str]:
    """Return (text, mime_type)."""
    if len(data) > MAX_FILE_BYTES:
        raise UnsupportedFile("file is larger than 10 MB")
    ext = PurePath(filename).suffix.lower()
    if ext not in SUPPORTED:
        raise UnsupportedFile(f"unsupported file type '{ext}'; use PDF, DOCX, MD, HTML or TXT")
    mime = SUPPORTED[ext]

    if ext == ".pdf":
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError

        try:
            reader = PdfReader(io.BytesIO(data))
            text = "\n\n".join(page.extract_text() or "" for page in reader.pages)
        except PdfReadError as e:
            raise UnsupportedFile(f"could not read PDF: {e}") from None
    elif ext == ".docx":
        import docx

        try:
            d = docx.Document(io.BytesIO(data))
        except Exception as e:  # python-docx raises several types for bad files
            raise UnsupportedFile(f"could not read DOCX: {type(e).__name__}") from None
        parts = []
        for p in d.paragraphs:
            if not p.text.strip():
                continue
            style = (p.style.name or "").lower() if p.style is not None else ""
            parts.append(("# " if style.startswith("heading") else "") + p.text)
        for table in d.tables:
            for row in table.rows:
                parts.append(" | ".join(c.text.strip() for c in row.cells))
        text = "\n\n".join(parts)
    elif ext in (".html", ".htm"):
        text = html_to_text(_decode(data))
    else:
        text = _decode(data)

    text = text.strip()
    if not text:
        raise UnsupportedFile("no text found in file (scanned PDFs need OCR, not supported)")
    return text, mime
