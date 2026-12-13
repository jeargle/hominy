"""Dates in text, as hominy partial dates (``hominy.main.dates``)."""

import re
from datetime import UTC, datetime
from functools import lru_cache

from hominy.main.dates import parse_partial_date

_YEAR = re.compile(r"\b(\d{4})(?!\d)")
#: Words that make a date without a year a date rather than a length of time
#: ("last Tuesday", "two weeks ago", but not "two weeks").
_ANCHORED = re.compile(
    r"\b(?:yesterday|today|tonight|tomorrow|ago|last|next|this|"
    r"jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|"
    r"mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)",
    re.IGNORECASE,
)
_CLOCK = re.compile(r"\b\d{1,2}(?::\d{2}|\s*[ap]\.?m\b)", re.IGNORECASE)
_FORMATS = {
    "year": "%Y",
    "month": "%Y-%m",
    "week": "%Y-%m-%d",
    "day": "%Y-%m-%d",
    "time": "%Y-%m-%dT%H:%M",
}


@lru_cache(maxsize=16)
def _parser(base: datetime | None):
    from dateparser.date import DateDataParser

    settings = {
        "PREFER_DAY_OF_MONTH": "first",
        "PREFER_DATES_FROM": "past",
        "RETURN_AS_TIMEZONE_AWARE": False,
    }
    if base is not None:
        settings["RELATIVE_BASE"] = base
    return DateDataParser(languages=["en"], settings=settings)


def to_partial_date(text: str, base: datetime | None = None) -> str | None:
    """``"June 17, 1972"`` -> ``"1972-06-17"``, ``"June 1972"`` ->
    ``"1972-06"``: only as precise as the text. Relative dates ("yesterday",
    "last May") need ``base``, the date the text was written or retrieved;
    without it they give None, as does anything that isn't a date."""
    if base is not None and base.tzinfo is not None:
        base = base.astimezone(UTC).replace(tzinfo=None)
    years = _YEAR.findall(text)
    if not years and (base is None or not _ANCHORED.search(text)):
        return None
    data = _parser(base).get_date_data(text)
    when = data.date_obj
    if when is None:
        return None
    # "the 1970s" parses as today; a year in the text must be the year found.
    if years and str(when.year) not in years:
        return None
    period = data.period or "day"
    if period == "day" and _CLOCK.search(text):
        period = "time"
    try:
        return parse_partial_date(when.strftime(_FORMATS.get(period, "%Y-%m-%d")))
    except ValueError:
        return None
