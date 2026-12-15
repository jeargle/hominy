"""Loading the spaCy pipeline, which is an optional dependency."""

import os
from functools import lru_cache

#: The spaCy model; ``HOMINY_SPACY_MODEL`` picks another (e.g. a larger one).
DEFAULT_MODEL = "en_core_web_sm"


class MiningUnavailable(RuntimeError):
    """spaCy or its model isn't installed."""


def model_name() -> str:
    return os.environ.get("HOMINY_SPACY_MODEL", DEFAULT_MODEL)


@lru_cache(maxsize=4)
def load_nlp(model: str | None = None):
    """The spaCy pipeline (loaded once)."""
    model = model or model_name()
    try:
        import spacy
    except ImportError:
        raise MiningUnavailable(
            "text mining needs spaCy: install it with `uv sync --extra mining`"
        ) from None
    try:
        return spacy.load(model)
    except OSError:
        raise MiningUnavailable(
            f"the spaCy model {model!r} isn't installed: "
            "`uv sync --extra mining` installs en_core_web_sm"
        ) from None
