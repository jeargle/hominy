"""Partial dates: as much of a date and time as is known.

OSINT dates are often incomplete: a year ("1972"), a month ("1972-06"), a
day ("1972-06-17"), or a moment ("1972-06-17T02:30"). A partial date is kept
as the ISO 8601 prefix of what's known, so strings sort in time order and
"1972" sorts before "1972-06-17":

- ``YYYY``, ``YYYY-MM``, ``YYYY-MM-DD``
- ``YYYY-MM-DDTHH:MM`` or ``YYYY-MM-DDTHH:MM:SS``, optionally ending in ``Z``.
  A time given with a UTC offset (``+02:00``) is converted to UTC and ends
  in ``Z``; a time with neither is local time at the event, zone unknown.

``parse_partial_date`` checks and normalizes one (a space may stand for the
``T``; ``date`` and ``datetime`` objects are accepted too).
"""

import datetime as dt
import re
from typing import Annotated, Any

from pydantic import BeforeValidator

_PATTERN = re.compile(
    r"^(?P<year>\d{4})"
    r"(?:-(?P<month>\d{2})"
    r"(?:-(?P<day>\d{2})"
    r"(?:[T ](?P<hour>\d{2}):(?P<minute>\d{2})(?::(?P<second>\d{2}))?"
    r"(?P<zone>Z|[+-]\d{2}:?\d{2})?)?)?)?$"
)

FORMATS_HELP = "YYYY, YYYY-MM, YYYY-MM-DD or YYYY-MM-DD HH:MM"


def parse_partial_date(value: Any) -> str | None:
    """Normalize a partial date (see the module docstring), or raise
    ``ValueError``. None and empty strings give None."""
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        if value.tzinfo is not None:
            return value.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        return value.strftime("%Y-%m-%dT%H:%M:%S")
    if isinstance(value, dt.date):
        return value.isoformat()
    text = str(value).strip()
    if not text:
        return None
    m = _PATTERN.match(text)
    if m is None:
        raise ValueError(f"not a date: {text!r} (use {FORMATS_HELP})")
    parts = m.groupdict()
    year, month, day = parts["year"], parts["month"], parts["day"]
    try:
        if parts["hour"] is not None:
            when = dt.datetime(
                int(year),
                int(month),
                int(day),
                int(parts["hour"]),
                int(parts["minute"]),
                int(parts["second"] or 0),
            )
        else:
            dt.date(int(year), int(month or 1), int(day or 1))
            return "-".join(p for p in (year, month, day) if p)
    except ValueError:
        raise ValueError(f"not a real date: {text!r}") from None

    fmt = "%Y-%m-%dT%H:%M" + (":%S" if parts["second"] else "")
    zone = parts["zone"]
    if zone is None:
        return when.strftime(fmt)
    if zone != "Z":
        sign = 1 if zone[0] == "+" else -1
        digits = zone[1:].replace(":", "")
        offset = dt.timedelta(hours=int(digits[:2]), minutes=int(digits[2:]))
        when = (when - sign * offset).replace(tzinfo=None)
    return when.strftime(fmt) + "Z"


def sort_key(value: str | None) -> tuple:
    """Key ordering partial dates in time; unknown dates go last."""
    if not value:
        return (1, "")
    return (0, value.removesuffix("Z"))


def is_before(a: str, b: str) -> bool:
    """Whether ``a`` is certainly before ``b``, compared to the precision
    both have: "1972-06" isn't before "1972", nor "1972" before "1972-06"."""
    a, b = a.removesuffix("Z"), b.removesuffix("Z")
    n = min(len(a), len(b))
    return a[:n] < b[:n]


PartialDate = Annotated[str | None, BeforeValidator(parse_partial_date)]
