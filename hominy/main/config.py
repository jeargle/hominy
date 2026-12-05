"""Runtime configuration, read from environment variables."""

import os

DEFAULT_DATABASE_URL = "sqlite:///hominy.db"


def database_url() -> str:
    """Database URL from ``HOMINY_DATABASE_URL``, defaulting to ./hominy.db."""
    return os.environ.get("HOMINY_DATABASE_URL", DEFAULT_DATABASE_URL)
