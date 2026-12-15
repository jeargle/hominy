"""Small PDF and EPUB files built in memory, for the mining adapter tests."""

import io
import zipfile


def make_pdf(pages: list[list[str]]) -> bytes:
    """A PDF with one page per item of ``pages``, each a list of lines in
    Helvetica."""
    objects: list[bytes] = []
    n = len(pages)
    # 1: catalog, 2: pages, 3: font, then a page and its content per page.
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n))
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i, lines in enumerate(pages):
        body = ["BT", "/F1 12 Tf", "14 TL", "72 720 Td"]
        for line in lines:
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            body.append(f"({escaped}) Tj T*")
        body.append("ET")
        stream = "\n".join(body).encode("latin-1")
        page = (
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>"
        )
        objects.append(page.encode())
        objects.append(
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream"
        )
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % number + obj + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        out.write(b"%010d 00000 n \n" % offset)
    out.write(
        b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
        % (len(objects) + 1, xref)
    )
    return out.getvalue()


def make_epub(title: str, chapters: list[tuple[str, str]], nav: bool = True) -> bytes:
    """An EPUB with ``chapters`` of ``(toc title, XHTML body)``, with an
    EPUB 3 nav table of contents, or an EPUB 2 NCX one when ``nav`` is
    false."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as book:
        book.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        book.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
            '<rootfile full-path="OEBPS/content.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        items, refs, links, points = [], [], [], []
        for i, (toc_title, body) in enumerate(chapters, 1):
            href = f"text/ch{i}.xhtml"
            items.append(
                f'<item id="ch{i}" href="{href}" media-type="application/xhtml+xml"/>'
            )
            refs.append(f'<itemref idref="ch{i}"/>')
            links.append(f'<li><a href="{href}#top">{toc_title}</a></li>')
            points.append(
                f'<navPoint id="p{i}"><navLabel><text>{toc_title}</text></navLabel>'
                f'<content src="{href}"/></navPoint>'
            )
            book.writestr(
                f"OEBPS/{href}",
                '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml">'
                f"<head><title>x</title></head><body>{body}</body></html>",
            )
        if nav:
            items.append(
                '<item id="nav" href="nav.xhtml" '
                'media-type="application/xhtml+xml" properties="nav"/>'
            )
            book.writestr(
                "OEBPS/nav.xhtml",
                '<html xmlns="http://www.w3.org/1999/xhtml" '
                'xmlns:epub="http://www.idpf.org/2007/ops"><body>'
                f'<nav epub:type="toc"><ol>{"".join(links)}</ol></nav></body></html>',
            )
            spine = "<spine>"
        else:
            items.append(
                '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
            )
            book.writestr(
                "OEBPS/toc.ncx",
                '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>'
                f"{''.join(points)}</navMap></ncx>",
            )
            spine = '<spine toc="ncx">'
        book.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" '
            'version="3.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f"<dc:title>{title}</dc:title><dc:creator>Jane Roe</dc:creator>"
            "<dc:language>en</dc:language></metadata>"
            f"<manifest>{''.join(items)}</manifest>{spine}{''.join(refs)}</spine>"
            "</package>",
        )
    return out.getvalue()
