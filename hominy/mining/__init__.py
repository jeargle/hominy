"""Text mining: find what a document says about one element.

Classic NLP, no language models: spaCy named entities and dependency
patterns, phrase and fuzzy matching of the subject's names, regexes and
``phonenumbers`` for identifiers, and ``dateparser`` for dates. Nothing is
written to the database yet; the result is a list of findings, each with a
confidence, that a person can review.

- ``document``: the text and where it came from (``Document``, ``Anchor``).
- ``findings``: ``Finding``, confidence weights, claims, and ``to_source``.
- ``subject``: the element mined for (``Subject``, ``load_subject``).
- ``extract``: ``mine`` and ``mine_element``, the entry points.
- ``cli`` and ``app``: ``hominy-mine`` and ``POST /api/mine``.
- ``crawl``: a polite web crawler; ``crawl_cli`` is ``hominy-crawl``.

spaCy and the other libraries are optional: ``uv sync --extra mining``.
"""
