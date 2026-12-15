"""Source adapters: turn a file or a web page into a ``Document`` to mine.

- ``irc``: IRC logs (irssi, WeeChat, ZNC), anchored by nick, time, channel
  and log line, so "I work at X" said by the subject's nick is about it.
- ``web``: web pages, fetched with httpx2 and read with trafilatura.
- ``pdf``: PDF files (pypdf), anchored by page and outline chapter.
- ``epub``: EPUB books, anchored by chapter.
- ``text``: plain text, as phase one read it.

``load_document`` picks the adapter from the content, its file name or its
content type; ``read_path`` and ``fetch_document`` read a file or a URL.
``hominy.mining.store.save_datafile`` keeps the raw file as a DataFile.
"""

from pathlib import Path

from hominy.mining.document import Document

FORMATS = ("text", "irc", "html", "pdf", "epub")

_EXTENSIONS = {
    ".txt": "text",
    ".md": "text",
    ".log": "irc",
    ".weechatlog": "irc",
    ".htm": "html",
    ".html": "html",
    ".xhtml": "html",
    ".pdf": "pdf",
    ".epub": "epub",
}
_CONTENT_TYPES = {
    "text/plain": "text",
    "text/html": "html",
    "application/xhtml+xml": "html",
    "application/pdf": "pdf",
    "application/epub+zip": "epub",
}


def detect_format(
    data: bytes, filename: str | None = None, content_type: str | None = None
) -> str:
    """Which of ``FORMATS`` ``data`` is in: from its first bytes (PDF, EPUB,
    HTML), its ``content_type``, its file name's extension, or whether its
    lines look like an IRC log; otherwise ``text``."""
    from hominy.mining.adapters.epub import is_epub
    from hominy.mining.adapters.irc import detect_format as irc_format

    if data[:5] == b"%PDF-":
        return "pdf"
    if is_epub(data):
        return "epub"
    head = data[:1024].lstrip().lower()
    if head.startswith((b"<!doctype html", b"<html")):
        return "html"
    if content_type:
        found = _CONTENT_TYPES.get(content_type.split(";")[0].strip().lower())
        if found and found != "text":
            return found
    if filename:
        found = _EXTENSIONS.get(Path(filename).suffix.lower())
        if found == "irc" and irc_format(decode(data[:65536])) is None:
            return "text"
        if found:
            return found
    return "irc" if _mostly_irc(decode(data[:65536])) else "text"


def _mostly_irc(text: str) -> bool:
    from hominy.mining.adapters.irc import parse

    lines = [line for line in text.splitlines() if line.strip()][:200]
    if not lines:
        return False
    try:
        messages = parse("\n".join(lines))
    except ValueError:
        return False
    return len(messages) >= len(lines) / 2


def decode(data: bytes) -> str:
    """Text bytes as UTF-8, or else Windows-1252 (old IRC logs)."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def load_document(
    data: bytes,
    format: str | None = None,
    *,
    filename: str | None = None,
    content_type: str | None = None,
    channel: str | None = None,
    network: str | None = None,
    date: str | None = None,
    **fields,
) -> Document:
    """A ``Document`` of ``data``, read as ``format`` (default: detected).
    ``channel``, ``network`` and ``date`` are for IRC logs. Other keyword
    arguments (``url``, ``retrieved_at``, ``datafile_uuid``) go to the
    ``Document``. Raises ``ValueError`` for an unknown format or a file that
    can't be read as its format."""
    format = format or detect_format(data, filename, content_type)
    if format == "text":
        return Document(decode(data), title=filename, **fields)
    if format == "irc":
        from hominy.mining.adapters.irc import irc_document

        return irc_document(
            decode(data),
            channel=channel,
            network=network,
            date=date,
            filename=filename,
            **fields,
        )
    if format == "html":
        from hominy.mining.adapters.web import html_document

        return html_document(data, **fields)
    if format == "pdf":
        from hominy.mining.adapters.pdf import pdf_document

        return pdf_document(data, filename=filename, **fields)
    if format == "epub":
        from hominy.mining.adapters.epub import epub_document

        return epub_document(data, filename=filename, **fields)
    raise ValueError(f"unknown format {format!r}: use {', '.join(FORMATS)}")


def read_path(path: str | Path, format: str | None = None, **options):
    """``(document, data)`` for a file: its ``Document`` and raw bytes."""
    path = Path(path)
    data = path.read_bytes()
    return load_document(data, format, filename=path.name, **options), data


def fetch_document(url: str, format: str | None = None, *, client=None, **options):
    """``(document, fetched)`` for a URL: its ``Document`` (``url`` and
    ``retrieved_at`` from the fetch) and the ``web.Fetched`` response."""
    from hominy.mining.adapters.web import fetch

    fetched = fetch(url, client=client)
    document = load_document(
        fetched.content,
        format,
        filename=fetched.filename,
        content_type=fetched.content_type,
        url=fetched.url,
        retrieved_at=fetched.retrieved_at,
        **options,
    )
    return document, fetched
