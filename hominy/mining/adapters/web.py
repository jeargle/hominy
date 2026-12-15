"""Web pages: fetch with httpx2 (the HTTP client the test suite already
uses), and read the main text and metadata with trafilatura (falling back to
all the visible text when it finds no article).
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

from hominy.mining.adapters._html import html_to_text
from hominy.mining.document import Document

#: Pages bigger than this aren't read.
MAX_BYTES = 50 * 1024 * 1024
USER_AGENT = "hominy (text mining; +https://github.com/jeargle/hominy)"


@dataclass
class Fetched:
    """A fetched ``url`` (after redirects): its ``content``, ``content_type``
    (without parameters) and when it was ``retrieved_at``."""

    url: str
    content: bytes
    content_type: str | None
    retrieved_at: datetime
    status: int
    #: Where a redirect (fetched with ``follow_redirects=False``) points.
    location: str | None = None

    @property
    def filename(self) -> str:
        """A file name for the snapshot: the last part of the path, or the
        host for a page at ``/``."""
        parts = urlsplit(self.url)
        name = parts.path.rstrip("/").rsplit("/", 1)[-1]
        if not name:
            name = parts.hostname or "page"
        if self.content_type == "text/html" and not name.endswith((".htm", ".html")):
            name += ".html"
        return name


def fetch(
    url: str, *, client=None, timeout: float = 30.0, follow_redirects: bool = True
) -> Fetched:
    """GET ``url`` (http or https), following redirects (unless
    ``follow_redirects`` is false: then a redirect is returned, with its
    ``location``). Raises ``ValueError`` for another scheme, an error status
    or a page over ``MAX_BYTES``."""
    import httpx2

    if urlsplit(url).scheme not in ("http", "https"):
        raise ValueError(f"can only fetch http and https URLs, not {url!r}")
    own = client is None
    client = client or httpx2.Client(
        follow_redirects=True,
        timeout=timeout,
        headers={"User-Agent": USER_AGENT},
    )
    try:
        with client.stream("GET", url, follow_redirects=follow_redirects) as response:
            if response.status_code >= 400:
                raise ValueError(f"{url}: HTTP {response.status_code}")
            chunks, size = [], 0
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError(f"{url}: bigger than {MAX_BYTES} bytes")
                chunks.append(chunk)
            content_type = response.headers.get("content-type")
            return Fetched(
                url=str(response.url),
                content=b"".join(chunks),
                content_type=content_type.split(";")[0].strip().lower()
                if content_type
                else None,
                retrieved_at=datetime.now(UTC),
                status=response.status_code,
                location=response.headers.get("location")
                if response.is_redirect
                else None,
            )
    except httpx2.HTTPError as e:
        raise ValueError(f"{url}: {e}") from None
    finally:
        if own:
            client.close()


def html_document(html: str | bytes, *, url: str | None = None, **fields) -> Document:
    """A ``Document`` of a web page's main text, with its title and
    trafilatura's metadata (author, date, site name, description) in
    ``info``. Other keyword arguments (``retrieved_at``, ``datafile_uuid``)
    go to the ``Document``."""
    import trafilatura

    if isinstance(html, bytes):
        html = _decode(html)
    text = trafilatura.extract(
        html,
        url=url,
        output_format="txt",
        include_comments=False,
        include_tables=True,
        favor_recall=True,
    )
    extractor = "trafilatura"
    if not text or not text.strip():
        text, extractor = html_to_text(html), "html"

    info: dict = {"extractor": extractor}
    title = None
    # Only a date the page states in its markup, not one guessed from the text.
    meta = trafilatura.extract_metadata(
        html,
        default_url=url,
        date_config={"extensive_search": False, "original_date": True},
    )
    if meta is not None:
        title = meta.title
        for name in ("author", "date", "sitename", "description", "hostname"):
            value = getattr(meta, name, None)
            if value:
                info[name] = value
    return Document(
        text.strip(), url=url, format="html", title=title, info=info, **fields
    )


def _decode(data: bytes) -> str:
    """HTML bytes as text, in the encoding the page declares (or UTF-8)."""
    from bs4.dammit import UnicodeDammit

    decoded = UnicodeDammit(data, is_html=True).unicode_markup
    return decoded if decoded is not None else data.decode("utf-8", "replace")
