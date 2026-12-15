"""Plain text from HTML, one line per block (paragraph, heading, list
item...), for pages trafilatura finds no article in and for EPUB chapters."""

#: Tags that start and end a line of text.
BLOCKS = (
    *("address", "article", "aside", "blockquote", "dd", "div", "dl", "dt"),
    *("figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5"),
    *("h6", "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section"),
    *("table", "td", "th", "tr", "ul"),
)
#: Tags whose text isn't part of the document.
HIDDEN = ("script", "style", "noscript", "template", "head", "svg")


def soup(markup: str | bytes):
    from bs4 import BeautifulSoup

    return BeautifulSoup(markup, "html.parser")


def html_to_text(markup: str | bytes) -> str:
    """The visible text of an HTML document or fragment: blocks on lines of
    their own, runs of whitespace as one space, no blank lines."""
    tree = soup(markup)
    return tree_to_text(tree.body or tree)


def tree_to_text(tree) -> str:
    for tag in tree.find_all(HIDDEN):
        tag.decompose()
    for tag in tree.find_all("br"):
        tag.replace_with("\n")
    for tag in tree.find_all(BLOCKS):
        tag.insert_before("\n")
        tag.append("\n")
    lines = (" ".join(line.split()) for line in tree.get_text().split("\n"))
    return "\n".join(line for line in lines if line)


def first_heading(tree) -> str | None:
    for level in ("h1", "h2", "h3"):
        tag = tree.find(level)
        if tag is not None:
            text = " ".join(tag.get_text(" ").split())
            if text:
                return text
    return None
