"""Identifiers in text: emails, URLs, IP addresses, handles and phones.

Regexes find the first four (IPs are checked with ``ipaddress``), and
``phonenumbers`` finds phone numbers. Values are normalized the way
``hominy.identifier.models.normalize`` stores them, so they compare equal
to identifiers in the database.
"""

import ipaddress
import re
from dataclasses import dataclass

from hominy.identifier.models import normalize

EMAIL = re.compile(
    r"(?<![\w.+-])[A-Za-z0-9._%+-]+@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?![\w-])"
)
URL = re.compile(r"\b(?:https?://|www\.)[^\s<>\"'\[\]{}|\\^`]+", re.IGNORECASE)
IPV4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.]*\w)")
IPV6 = re.compile(r"(?<![\w:])[0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7}(?![\w:])")
HANDLE = re.compile(r"(?<![\w@./])@([A-Za-z0-9_]{1,30})(?![\w@])")
#: Punctuation that ends a sentence rather than a URL.
_URL_TRAILING = ".,;:!?'\")"


@dataclass(frozen=True)
class Match:
    kind: str
    value: str
    start: int
    end: int
    extractor: str


def find_identifiers(text: str, region: str | None = "US") -> list[Match]:
    """Every identifier in ``text``, in order. Phone numbers without a
    country code are read as numbers of ``region`` (None: only numbers
    written with ``+``)."""
    found: list[Match] = []

    def add(kind: str, value: str, start: int, end: int, extractor: str) -> None:
        if not any(m.start < end and start < m.end for m in found):
            found.append(Match(*normalize(kind, value), start, end, extractor))

    for m in EMAIL.finditer(text):
        add("email", m.group(), m.start(), m.end(), "regex-email")
    for m in URL.finditer(text):
        value = _strip_url(m.group())
        add("url", value, m.start(), m.start() + len(value), "regex-url")
    for pattern in (IPV4, IPV6):
        for m in pattern.finditer(text):
            try:
                ip = ipaddress.ip_address(m.group())
            except ValueError:
                continue
            add("ip", str(ip), m.start(), m.end(), "regex-ip")
    for m in HANDLE.finditer(text):
        add("username", m.group(1), m.start(), m.end(), "regex-handle")
    for m in _phones(text, region):
        add("phone", m[0], m[1], m[2], "phonenumbers")
    return sorted(found, key=lambda m: m.start)


def _strip_url(url: str) -> str:
    while url and url[-1] in _URL_TRAILING:
        # Keep a closing parenthesis the URL opened: wiki/Foo_(bar).
        if url[-1] == ")" and url.count("(") >= url.count(")"):
            break
        url = url[:-1]
    return url


def _phones(text: str, region: str | None) -> list[tuple[str, int, int]]:
    import phonenumbers

    matcher = phonenumbers.PhoneNumberMatcher(
        text, region, leniency=phonenumbers.Leniency.VALID
    )
    return [
        (
            phonenumbers.format_number(m.number, phonenumbers.PhoneNumberFormat.E164),
            m.start,
            m.end,
        )
        for m in matcher
    ]
