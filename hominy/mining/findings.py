"""Findings, their confidence, and how they become ``Source`` records.

A ``Finding`` is one thing an extractor saw at one place in a document:

- ``mention``: the subject is named (``about = {"element_uuid", "name"}``).
- ``identifier``: an email, URL, IP, handle or phone number
  (``{"kind", "value", "subject"}``, ``subject`` true when the subject
  already has that identifier).
- ``entity``: a person, organization, place or event spaCy recognized
  (``{"label", "types", "name"}``).
- ``date``: a date, as a hominy partial date (``{"value"}``).
- ``relationship``: a candidate relationship between the subject and
  something else (``{"kind", "from", "to", "rule", "date"}``, each end either
  ``{"element_uuid", "name"}`` for the subject or ``{"name", "label",
  "types"}``).

Its ``score`` is the extractor's base weight times how well it matched.
Findings that make the same claim (the same identifier, the same
relationship...) combine as ``1 - prod(1 - score)``: each one is more
evidence.
"""

import math
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field

from hominy.mining.document import Document, describe_location

#: How much a perfect match of each extractor is worth.
BASE_WEIGHTS = {
    # Identifiers: the pattern leaves little doubt.
    "regex-email": 0.9,
    "regex-url": 0.9,
    "regex-ip": 0.9,
    "regex-handle": 0.7,
    "phonenumbers": 0.9,
    # The subject's names.
    "name-exact": 0.9,
    "name-fuzzy": 0.7,
    "name-partial": 0.4,
    # In chat logs: "I", "me", "my" said by the subject's nick, and its nick.
    "speaker": 0.8,
    "nick": 0.7,
    # Entities and dates.
    "ner": 0.6,
    "dateparser": 0.8,
    # Relationships.
    "dependency": 0.6,
    "cooccurrence": 0.3,
}


def confidence(extractor: str, quality: float = 1.0) -> float:
    """Base weight of ``extractor`` times match ``quality`` (0 to 1)."""
    return round(BASE_WEIGHTS[extractor] * max(0.0, min(1.0, quality)), 4)


def combine(scores: Iterable[float]) -> float:
    """Confidence of a claim several findings support: ``1 - prod(1 - c)``."""
    return round(1 - math.prod(1 - c for c in scores), 4)


@dataclass
class Finding:
    type: str
    extractor: str
    start: int
    end: int
    text: str
    score: float
    about: dict
    snippet: str = ""
    location: dict = field(default_factory=dict)

    def claim_key(self) -> tuple:
        """Findings with the same key say the same thing."""
        a = self.about
        if self.type == "mention":
            return ("mention", a["element_uuid"] or a["name"].lower())
        if self.type == "identifier":
            return ("identifier", a["kind"], a["value"])
        if self.type == "entity":
            return ("entity", a["label"], a["name"].lower())
        if self.type == "date":
            return ("date", a["value"])
        if self.type == "relationship":
            ends = (_end_key(a["from"]), _end_key(a["to"]))
            if a.get("undirected"):
                ends = tuple(sorted(ends))
            return ("relationship", a["kind"], *ends)
        return (self.type, self.text.lower())

    def to_dict(self) -> dict:
        return asdict(self)


def _end_key(end: dict) -> str:
    return end.get("element_uuid") or end["name"].lower()


def claims(findings: list[Finding]) -> list[dict]:
    """Group findings that say the same thing: ``{"type", "about",
    "confidence", "findings"}`` (``findings`` indexes into the list), most
    confident first."""
    groups: dict[tuple, list[int]] = {}
    for i, finding in enumerate(findings):
        groups.setdefault(finding.claim_key(), []).append(i)
    result = []
    for indexes in groups.values():
        best = max(indexes, key=lambda i: findings[i].score)
        about = dict(findings[best].about)
        if findings[best].type == "relationship":
            dates = {findings[i].about.get("date") for i in indexes} - {None}
            about["date"] = sorted(dates)[0] if len(dates) == 1 else None
        result.append(
            {
                "type": findings[best].type,
                "about": about,
                "confidence": combine(findings[i].score for i in indexes),
                "findings": indexes,
            }
        )
    result.sort(key=lambda c: (-c["confidence"], c["findings"][0]))
    return result


def to_source(
    finding: Finding, document: Document, confidence: float | None = None
) -> dict:
    """The ``Source`` fields (as ``SourceIn`` takes them) recording that
    ``finding`` came from ``document``: the sentence is the quote, the
    extractor the method, and where it is the description. ``confidence``
    defaults to the finding's score; pass a claim's to use that."""
    result = source_fields(
        finding.to_dict() | {"location": document.locate(finding.start)},
        {"url": document.url, "datafile_uuid": document.datafile_uuid},
        confidence,
    )
    result["retrieved_at"] = document.retrieved_at
    return result


def source_fields(
    finding: dict, document: dict, confidence: float | None = None
) -> dict:
    """``to_source`` for a finding and its document's metadata as dicts (a
    ``Finding.to_dict()`` and a ``Document.metadata()``), as proposals keep
    them."""
    where = describe_location(finding.get("location") or {})
    rule = finding["about"].get("rule")
    return {
        "url": document.get("url"),
        "retrieved_at": document.get("retrieved_at"),
        "confidence": finding["score"] if confidence is None else confidence,
        "datafile_uuid": document.get("datafile_uuid"),
        "description": f"{where} (rule {rule})" if rule else where,
        "quote": finding.get("snippet") or finding["text"],
        "method": f"mining:{finding['extractor']}"[:64],
    }
