"""Place API schemas."""

from hominy.main.schemas import ElementIn, ElementRead

# Place


class PlaceIn(ElementIn):
    country: str | None = None
    state: str | None = None
    county: str | None = None
    city: str | None = None
    street: str | None = None
    street_number: str | None = None
    unit: str | None = None
    postal_code: str | None = None
    latitude: float | None = None
    longitude: float | None = None


class PlaceRead(ElementRead):
    country: str | None
    state: str | None
    county: str | None
    city: str | None
    street: str | None
    street_number: str | None
    unit: str | None
    postal_code: str | None
    latitude: float | None
    longitude: float | None
