"""PDF files, read with pypdf: one anchor per page (with the page's printed
label, "iv" or "12", when the PDF has labels), and chapters from the
top-level entries of its outline (bookmarks)."""

import io
import re

from hominy.mining.document import Anchor, Document

#: A word broken across lines with a hyphen: "inves-\ntigation".
_HYPHENATED = re.compile(r"(\w)-\n(\w)")


def pdf_document(data: bytes, *, filename: str | None = None, **fields) -> Document:
    """A ``Document`` of a PDF's text. ``info`` has the page count and the
    PDF's author, subject and creation date when it gives them. Raises
    ``ValueError`` for a file pypdf can't read or a password-protected one.
    Other keyword arguments (``url``, ``retrieved_at``, ``datafile_uuid``) go
    to the ``Document``."""
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("the PDF needs a password")
        labels = list(reader.page_labels)
        texts = [_page_text(page) for page in reader.pages]
    except PyPdfError as e:
        raise ValueError(f"can't read the PDF: {e}") from None

    chapters = _chapters(reader)
    parts, anchors, offset = [], [], 0
    for i, text in enumerate(texts):
        label = labels[i] if i < len(labels) else str(i + 1)
        anchors.append(Anchor(offset, page=label, chapter=chapters.get(i)))
        parts.append(text)
        offset += len(text) + 1

    info: dict = {"pages": len(texts)}
    meta = reader.metadata
    title = None
    if meta is not None:
        title = _clean(meta.title)
        for name in ("author", "subject"):
            value = _clean(getattr(meta, name, None))
            if value:
                info[name] = value
        try:
            created = meta.creation_date
        except (ValueError, TypeError):
            created = None
        if created is not None:
            info["created"] = created.isoformat()
    if not any(t.strip() for t in texts):
        info["warning"] = "no text: a scanned PDF needs OCR first"
    return Document(
        "\n".join(parts),
        anchors=anchors,
        format="pdf",
        title=title or filename,
        info=info,
        **fields,
    )


def _page_text(page) -> str:
    text = (page.extract_text() or "").replace("\r\n", "\n").replace("\f", "\n")
    text = _HYPHENATED.sub(r"\1\2", text)
    return "\n".join(line.rstrip() for line in text.strip().split("\n"))


def _chapters(reader) -> dict[int, str]:
    """Page index -> the title of a top-level outline entry starting there."""
    result: dict[int, str] = {}
    try:
        outline = reader.outline
    except Exception:  # a damaged outline shouldn't stop the text
        return result
    for item in outline:
        if isinstance(item, list):  # the children of the entry before
            continue
        try:
            page = reader.get_destination_page_number(item)
        except Exception:
            continue
        title = _clean(getattr(item, "title", None))
        if page is not None and page >= 0 and title:
            result.setdefault(page, title)
    return result


def _clean(value) -> str | None:
    if value is None:
        return None
    value = " ".join(str(value).split())
    return value or None
