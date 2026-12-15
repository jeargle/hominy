"""Documents to mine: text, where it came from, and where in it things are."""

from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

PAGE_BREAK = "\f"


#: Anchor fields that carry over to later offsets, in the order ``describe``
#: names them.
PLACES = ("channel", "chapter", "page", "time", "speaker")


@dataclass(frozen=True)
class Anchor:
    """From ``offset`` on, the text is on this page, in this chapter, in this
    channel, at this time or spoken by this speaker. Fields left None keep the
    earlier anchor's value.

    ``line`` says which line of the original file the text at ``offset``
    came from, for documents that leave lines out (an IRC log without its
    joins and parts); later lines count on from it."""

    offset: int
    page: str | None = None
    chapter: str | None = None
    speaker: str | None = None
    time: str | None = None
    channel: str | None = None
    line: int | None = None


@dataclass
class Document:
    """Text to mine, with the metadata a ``Source`` needs: the ``url`` it was
    read from, when (``retrieved_at``, timezone-aware), the hominy data file
    it is (``datafile_uuid``), and ``anchors`` that place character offsets on
    pages, in chapters or with speakers. Lines are counted from the text.

    With no page anchors, form feeds (as ``pdftotext`` writes them) start new
    pages.

    The source adapters (``hominy.mining.adapters``) also set ``format``
    (``irc``, ``html``, ``pdf``, ``epub``...), ``title``, ``info`` (other
    metadata: author, site name, network...) and ``sentence_per_line``, for
    text such as chat logs where every line is a sentence of its own."""

    text: str
    url: str | None = None
    retrieved_at: datetime | None = None
    datafile_uuid: UUID | str | None = None
    anchors: list[Anchor] = field(default_factory=list)
    format: str = "text"
    title: str | None = None
    info: dict = field(default_factory=dict)
    sentence_per_line: bool = False

    def __post_init__(self) -> None:
        if not any(a.page is not None for a in self.anchors) and (
            PAGE_BREAK in self.text
        ):
            self.anchors = self.anchors + page_anchors(self.text)
        self.anchors = sorted(self.anchors, key=lambda a: a.offset)
        self._line_starts = [0] + [
            i + 1 for i, ch in enumerate(self.text) if ch == "\n"
        ]
        # Where each anchor leaves things, so locate() can bisect: the
        # places so far, and the last line anchor as (file line, text line).
        self._offsets: list[int] = []
        self._states: list[tuple[dict, tuple[int, int] | None]] = []
        places: dict = {}
        line_base = None
        for anchor in self.anchors:
            places = places | {
                k: getattr(anchor, k) for k in PLACES if getattr(anchor, k) is not None
            }
            if anchor.line is not None:
                line_base = (anchor.line, self.line_of(anchor.offset))
            self._offsets.append(anchor.offset)
            self._states.append((places, line_base))

    def line_of(self, offset: int) -> int:
        """The line (from 1) of the text ``offset`` is on."""
        return bisect_right(self._line_starts, offset)

    def locate(self, offset: int) -> dict:
        """Where ``offset`` is: ``line`` (from 1, in the original file when
        anchors say so), and ``channel``, ``chapter``, ``page``, ``time`` and
        ``speaker`` when anchors say so."""
        line = self.line_of(offset)
        i = bisect_right(self._offsets, offset)
        if i == 0:
            return {"line": line}
        places, line_base = self._states[i - 1]
        if line_base is not None:
            line = line_base[0] + line - line_base[1]
        return {"line": line, **places}

    def speaker_at(self, offset: int) -> str | None:
        return self.locate(offset).get("speaker")

    def speakers(self) -> list[str]:
        """Everyone the anchors say speaks, in order of first appearance."""
        return list(dict.fromkeys(a.speaker for a in self.anchors if a.speaker))

    def describe(self, offset: int) -> str:
        """``locate`` as text: "page 3, line 120"."""
        return describe_location(self.locate(offset))

    def metadata(self) -> dict:
        result = {
            "format": self.format,
            "title": self.title,
            "url": self.url,
            "retrieved_at": self.retrieved_at.isoformat()
            if self.retrieved_at
            else None,
            "datafile_uuid": str(self.datafile_uuid) if self.datafile_uuid else None,
            "length": len(self.text),
        }
        if self.info:
            result["info"] = self.info
        speakers = self.speakers()
        if speakers:
            result["speakers"] = speakers
        return result


def describe_location(where: dict) -> str:
    """A ``Document.locate`` result as text: "page 3, line 120"."""
    parts = [f"{k} {where[k]}" for k in ("channel", "chapter", "page") if k in where]
    if "line" in where:
        parts.append(f"line {where['line']}")
    if "time" in where:
        parts.append(f"at {where['time']}")
    if "speaker" in where:
        parts.append(f"speaker {where['speaker']}")
    return ", ".join(parts)


def page_anchors(text: str) -> list[Anchor]:
    """Page anchors from form feeds: page 1 at the start, then one per
    form feed."""
    anchors = [Anchor(0, page="1")]
    page = 1
    for i, ch in enumerate(text):
        if ch == PAGE_BREAK:
            page += 1
            anchors.append(Anchor(i + 1, page=str(page)))
    return anchors
