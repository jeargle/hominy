"""Documents to mine: text, where it came from, and where in it things are."""

from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

PAGE_BREAK = "\f"


@dataclass(frozen=True)
class Anchor:
    """From ``offset`` on, the text is on this page, in this chapter or
    spoken by this speaker. Fields left None keep the earlier anchor's value."""

    offset: int
    page: str | None = None
    chapter: str | None = None
    speaker: str | None = None


@dataclass
class Document:
    """Text to mine, with the metadata a ``Source`` needs: the ``url`` it was
    read from, when (``retrieved_at``, timezone-aware), the hominy data file
    it is (``datafile_uuid``), and ``anchors`` that place character offsets on
    pages, in chapters or with speakers. Lines are counted from the text.

    With no page anchors, form feeds (as ``pdftotext`` writes them) start new
    pages."""

    text: str
    url: str | None = None
    retrieved_at: datetime | None = None
    datafile_uuid: UUID | str | None = None
    anchors: list[Anchor] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not any(a.page is not None for a in self.anchors) and (
            PAGE_BREAK in self.text
        ):
            self.anchors = self.anchors + page_anchors(self.text)
        self.anchors = sorted(self.anchors, key=lambda a: a.offset)
        self._line_starts = [0] + [
            i + 1 for i, ch in enumerate(self.text) if ch == "\n"
        ]

    def locate(self, offset: int) -> dict:
        """Where ``offset`` is: ``line`` (from 1), and ``page``, ``chapter``
        and ``speaker`` when anchors say so."""
        where: dict = {"line": bisect_right(self._line_starts, offset)}
        for anchor in self.anchors:
            if anchor.offset > offset:
                break
            for name in ("page", "chapter", "speaker"):
                value = getattr(anchor, name)
                if value is not None:
                    where[name] = value
        return where

    def describe(self, offset: int) -> str:
        """``locate`` as text: "page 3, line 120"."""
        where = self.locate(offset)
        parts = [f"{k} {where[k]}" for k in ("chapter", "page") if k in where]
        parts.append(f"line {where['line']}")
        if "speaker" in where:
            parts.append(f"speaker {where['speaker']}")
        return ", ".join(parts)

    def metadata(self) -> dict:
        return {
            "url": self.url,
            "retrieved_at": self.retrieved_at.isoformat()
            if self.retrieved_at
            else None,
            "datafile_uuid": str(self.datafile_uuid) if self.datafile_uuid else None,
            "length": len(self.text),
        }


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
