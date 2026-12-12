"""Runtime configuration, read from environment variables."""

import os

DEFAULT_DATABASE_URL = "sqlite:///hominy.db"


def database_url() -> str:
    """Database URL from ``HOMINY_DATABASE_URL``, defaulting to ./hominy.db."""
    return os.environ.get("HOMINY_DATABASE_URL", DEFAULT_DATABASE_URL)


DEFAULT_SESSION_MINUTES = 60


def session_minutes() -> int:
    """Minutes without a request before a login expires, from
    ``HOMINY_SESSION_MINUTES`` (default 60)."""
    return int(os.environ.get("HOMINY_SESSION_MINUTES", DEFAULT_SESSION_MINUTES))
