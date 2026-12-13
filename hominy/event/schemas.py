"""Event API schemas."""

from pydantic import Field

from hominy.main.dates import FORMATS_HELP, PartialDate
from hominy.main.schemas import ElementIn, ElementRead

# Event

_DATE_HELP = f"Partial date: {FORMATS_HELP}."


class EventIn(ElementIn):
    start: PartialDate = Field(None, description=_DATE_HELP)
    end: PartialDate = Field(
        None, description=f"{_DATE_HELP} Only for events that lasted."
    )
    approximate: bool | None = Field(None, description="The dates are uncertain.")


class EventRead(ElementRead):
    start: str | None
    end: str | None
    approximate: bool


# Timeline (the events an element is linked to)


class TimelineEntry(EventRead):
    kinds: list[str] = Field(
        description="How the element is linked to the event, e.g. "
        "'attended' or 'occurred_at'"
    )
