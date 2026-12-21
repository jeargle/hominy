"""Unknown API schemas."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from hominy.main.schemas import ElementIn, ElementRead

# Unknown


class UnknownIn(ElementIn):
    pass


class UnknownRead(ElementRead):
    pass


EntityType = Literal["person", "organization", "place", "event", "webpage", "platform"]


class ConvertIn(BaseModel):
    """Turn an Unknown into a known type."""

    model_config = ConfigDict(extra="forbid")

    type: EntityType = Field(description="The type it turned out to be")
    values: dict = Field(
        default_factory=dict,
        description="Fields of the new type to set at the same time "
        "(as for that type's update)",
    )
