"""Import every model module so SQLAlchemy and Alembic see all tables."""

from hominy.datafile import models as datafile_models
from hominy.event import models as event_models
from hominy.identifier import models as identifier_models
from hominy.main import models as main_models
from hominy.organization import models as organization_models
from hominy.person import models as person_models
from hominy.place import models as place_models
from hominy.project import models as project_models
from hominy.proposal import models as proposal_models
from hominy.relationship import models as relationship_models
from hominy.unknown import models as unknown_models
from hominy.user import models as user_models
from hominy.webpage import models as webpage_models

Base = main_models.Base

__all__ = [
    "Base",
    "datafile_models",
    "event_models",
    "identifier_models",
    "main_models",
    "organization_models",
    "person_models",
    "place_models",
    "project_models",
    "proposal_models",
    "relationship_models",
    "unknown_models",
    "user_models",
    "webpage_models",
]
