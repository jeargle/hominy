"""Import every model module so SQLAlchemy and Alembic see all tables."""

from hominy.datafile import models as datafile_models
from hominy.main import models as main_models
from hominy.organization import models as organization_models
from hominy.person import models as person_models
from hominy.place import models as place_models
from hominy.webpage import models as webpage_models

Base = main_models.Base

__all__ = [
    "Base",
    "datafile_models",
    "main_models",
    "organization_models",
    "person_models",
    "place_models",
    "webpage_models",
]
