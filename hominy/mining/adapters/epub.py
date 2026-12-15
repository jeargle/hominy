"""EPUB books: the chapters in reading order (the OPF spine), each anchored
with its title from the table of contents (EPUB 3 nav or EPUB 2 NCX) or its
first heading. Read with ``zipfile`` and BeautifulSoup; EbookLib isn't used
because of its AGPL license."""

import io
import posixpath
import xml.etree.ElementTree as ET
import zipfile
from urllib.parse import unquote, urldefrag

from hominy.mining.adapters._html import first_heading, soup, tree_to_text
from hominy.mining.document import Anchor, Document

#: Largest single file read from the archive (uncompressed).
MAX_MEMBER = 50 * 1024 * 1024
NS = {
    "c": "urn:oasis:names:tc:opendocument:xmlns:container",
    "opf": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
    "ncx": "http://www.daisy.org/z3986/2005/ncx/",
}


def is_epub(data: bytes) -> bool:
    """Whether ``data`` is a zip whose first entry says it's an EPUB."""
    return data[:4] == b"PK\x03\x04" and b"application/epub+zip" in data[:100]


def epub_document(data: bytes, *, filename: str | None = None, **fields) -> Document:
    """A ``Document`` of an EPUB's text, chapter by chapter. ``info`` has the
    book's authors, language, publisher and date when it gives them. Raises
    ``ValueError`` for a file that isn't a readable EPUB. Other keyword
    arguments (``url``, ``retrieved_at``, ``datafile_uuid``) go to the
    ``Document``."""
    try:
        book = zipfile.ZipFile(io.BytesIO(data))
        return _read(book, filename, fields)
    except (zipfile.BadZipFile, ET.ParseError, KeyError) as e:
        raise ValueError(f"not a readable EPUB: {e}") from None


def _member(book: zipfile.ZipFile, name: str) -> bytes:
    if book.getinfo(name).file_size > MAX_MEMBER:
        raise ValueError(f"{name} in the EPUB is too big")
    return book.read(name)


def _read(book: zipfile.ZipFile, filename, fields) -> Document:
    container = ET.fromstring(_member(book, "META-INF/container.xml"))
    rootfile = container.find(".//c:rootfile", NS)
    if rootfile is None:
        raise ValueError("not a readable EPUB: no rootfile in container.xml")
    opf_path = rootfile.get("full-path", "")
    opf = ET.fromstring(_member(book, opf_path))
    base = posixpath.dirname(opf_path)

    manifest = {}
    nav_href = None
    for item in opf.iterfind("opf:manifest/opf:item", NS):
        href = posixpath.normpath(posixpath.join(base, unquote(item.get("href", ""))))
        manifest[item.get("id")] = (href, item.get("media-type", ""))
        if "nav" in (item.get("properties") or "").split():
            nav_href = href
    spine = opf.find("opf:spine", NS)
    if spine is None:
        raise ValueError("not a readable EPUB: no spine")
    toc = {}
    if nav_href:
        toc = _nav_titles(book, nav_href)
    if not toc and spine.get("toc") in manifest:
        toc = _ncx_titles(book, manifest[spine.get("toc")][0])

    parts, anchors, offset = [], [], 0
    for itemref in spine.iterfind("opf:itemref", NS):
        if itemref.get("linear") == "no" or itemref.get("idref") not in manifest:
            continue
        href, media_type = manifest[itemref.get("idref")]
        if "html" not in media_type or href not in book.namelist():
            continue
        tree = soup(_member(book, href))
        title = toc.get(href) or first_heading(tree)
        text = tree_to_text(tree.body or tree)
        if not text:
            continue
        anchors.append(Anchor(offset, chapter=title or f"#{len(anchors) + 1}"))
        parts.append(text)
        offset += len(text) + 1

    meta = opf.find("opf:metadata", NS)
    info: dict = {"chapters": len(parts)}
    title = None
    if meta is not None:
        title = _text(meta.find("dc:title", NS))
        authors = [_text(e) for e in meta.iterfind("dc:creator", NS)]
        if any(authors):
            info["authors"] = [a for a in authors if a]
        for name in ("language", "publisher", "date"):
            value = _text(meta.find(f"dc:{name}", NS))
            if value:
                info[name] = value
    return Document(
        "\n".join(parts),
        anchors=anchors,
        format="epub",
        title=title or filename,
        info=info,
        **fields,
    )


def _text(element) -> str | None:
    if element is None or element.text is None:
        return None
    return " ".join(element.text.split()) or None


def _nav_titles(book, nav_href: str) -> dict[str, str]:
    """Chapter file -> title, from an EPUB 3 nav document's table of
    contents (the first entry for each file)."""
    tree = soup(_member(book, nav_href))
    nav = tree.find("nav", attrs={"epub:type": "toc"}) or tree.find("nav")
    if nav is None:
        return {}
    base = posixpath.dirname(nav_href)
    result: dict[str, str] = {}
    for link in nav.find_all("a", href=True):
        href = posixpath.normpath(
            posixpath.join(base, unquote(urldefrag(link["href"])[0]))
        )
        title = " ".join(link.get_text(" ").split())
        if title:
            result.setdefault(href, title)
    return result


def _ncx_titles(book, ncx_href: str) -> dict[str, str]:
    """Chapter file -> title, from an EPUB 2 NCX table of contents."""
    ncx = ET.fromstring(_member(book, ncx_href))
    base = posixpath.dirname(ncx_href)
    result: dict[str, str] = {}
    for point in ncx.iter(f"{{{NS['ncx']}}}navPoint"):
        label = point.find("ncx:navLabel/ncx:text", NS)
        content = point.find("ncx:content", NS)
        if label is None or content is None:
            continue
        src = unquote(urldefrag(content.get("src", ""))[0])
        href = posixpath.normpath(posixpath.join(base, src))
        title = _text(label)
        if title:
            result.setdefault(href, title)
    return result
