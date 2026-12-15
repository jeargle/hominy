"""Finding elements of a project that may be the same thing (fusion).

Two people, organizations, places, events or accounts of the same type are
a candidate when:

- they hold identifiers with the same kind and value on *different* nodes
  (``email`` counts most, then ``phone``, ``url``, ``username``...). Holding
  the very same node isn't evidence: a node is only shared on purpose;
- their names (with full names and aliases) are alike (a fuzzy score of 85
  or more), worth half the score.

These combine as ``1 - prod(1 - c)``. Pairs that a relationship already
links (they're known to be two), people of different sexes and accounts on
different platforms are left out. Of each pair, the element with more links
(or else the older one) is kept.
"""

from itertools import combinations

from sqlalchemy import select
from sqlalchemy.orm import Session

from hominy.main.models import Element
from hominy.mining.findings import combine

FUSION_TYPES = ("person", "organization", "place", "event", "account")
#: How much two different nodes with the same value say, by kind.
IDENTIFIER_WEIGHTS = {
    "email": 0.9,
    "phone": 0.8,
    "url": 0.7,
    "username": 0.6,
    "domain": 0.6,
    "name": 0.5,
    "ip": 0.4,
}
OTHER_WEIGHT = 0.5
NAME_WEIGHT = 0.5
NAME_THRESHOLD = 85
#: Lowest confidence for a pair to be proposed.
THRESHOLD = 0.3


def fusion_candidates(
    session: Session, project, subject_ids=None, threshold: float = THRESHOLD
) -> list[dict]:
    """Pairs of elements in ``project`` (an ORM Project) that may be the
    same, most likely first: ``{"keep", "drop", "confidence", "reasons"}``
    (``keep`` and ``drop`` ORM elements, ``reasons`` readable text). With
    ``subject_ids`` (element ids), only pairs with at least one of them."""
    from hominy.identifier.api import request_name_list
    from hominy.main.api import link_rows
    from hominy.project.models import project_element as pe

    members = select(pe.c.element_id).where(pe.c.project_id == project.id)
    elements = session.scalars(
        select(Element)
        .where(Element.id.in_(members), Element.type.in_(FUSION_TYPES))
        .order_by(Element.id)
    ).all()
    if not elements:
        return []
    ids = [e.id for e in elements]
    links = link_rows(session, ids)
    linked = {frozenset((a, b)) for a, b, _kind, rel in links if rel is not None}
    degree: dict[int, int] = {}
    for a, b, _kind, _rel in links:
        degree[a] = degree.get(a, 0) + 1
        degree[b] = degree.get(b, 0) + 1
    held = _held_identifiers(session, elements)

    names = {}
    for e in elements:
        if e.type in ("person", "organization"):
            names[e.id] = request_name_list(session, e.uuid)
        else:
            names[e.id] = [e.name] if e.name else []

    by_type: dict[str, list[Element]] = {}
    for e in elements:
        by_type.setdefault(e.type, []).append(e)
    result = []
    for group in by_type.values():
        for a, b in combinations(group, 2):
            if subject_ids is not None and not ({a.id, b.id} & set(subject_ids)):
                continue
            if frozenset((a.id, b.id)) in linked or _conflict(a, b):
                continue
            reasons, scores = _evidence(a, b, held, names)
            confidence = combine(scores)
            if scores and confidence >= threshold:
                keep, drop = sorted((a, b), key=lambda e: (-degree.get(e.id, 0), e.id))
                result.append(
                    {
                        "keep": keep,
                        "drop": drop,
                        "confidence": confidence,
                        "reasons": reasons,
                    }
                )
    result.sort(key=lambda c: (-c["confidence"], c["keep"].id, c["drop"].id))
    return result


def _held_identifiers(session, elements) -> dict[int, dict[tuple, set[int]]]:
    """For each element: ``(kind, value)`` -> the identifier nodes it holds
    with that value (linked by a relationship, through its accounts, or an
    account's username)."""
    from hominy.identifier.models import Identifier
    from hominy.relationship.models import Relationship
    from hominy.webpage.models import Account

    ids = [e.id for e in elements]
    held: dict[int, dict[tuple, set[int]]] = {i: {} for i in ids}

    def hold(owner, identifier_id, kind, value):
        if owner in held:
            held[owner].setdefault((kind, value), set()).add(identifier_id)

    rel = Relationship.__table__
    for end, other in ((rel.c.from_id, rel.c.to_id), (rel.c.to_id, rel.c.from_id)):
        rows = session.execute(
            select(end, Identifier.id, Identifier.kind, Identifier.value)
            .join(Identifier, Identifier.id == other)
            .where(end.in_(ids))
        )
        for owner, identifier_id, kind, value in rows:
            hold(owner, identifier_id, kind, value)
    acc = Account.__table__
    rows = session.execute(
        select(acc.c.id, acc.c.person_id, acc.c.organization_id, Identifier.id)
        .add_columns(Identifier.kind, Identifier.value)
        .join(Identifier, Identifier.id == acc.c.identifier_id)
    )
    for account, person, organization, identifier_id, kind, value in rows:
        for owner in (account, person, organization):
            hold(owner, identifier_id, kind, value)
    return held


def _conflict(a: Element, b: Element) -> bool:
    """Whether the two can't be the same: people of different sexes, or
    accounts on different platforms."""
    if a.type == "person" and a.sex and b.sex:
        return a.sex.strip().lower() != b.sex.strip().lower()
    if a.type == "account":
        return a.platform_id != b.platform_id
    return False


def _evidence(a, b, held, names) -> tuple[list[str], list[float]]:
    from hominy.mining.extract import _best_fuzzy

    reasons, scores = [], []
    for key in sorted(held[a.id].keys() & held[b.id].keys()):
        if held[a.id][key] == held[b.id][key]:
            continue  # the same node: shared on purpose, not evidence
        kind, value = key
        scores.append(IDENTIFIER_WEIGHTS.get(kind, OTHER_WEIGHT))
        reasons.append(f"both have {kind} {value} (different nodes)")
    best = (0.0, "", "")
    for name in names[a.id]:
        if not names[b.id]:
            break
        other, score = _best_fuzzy(name, names[b.id])
        if score > best[0]:
            best = (score, name, other)
    if best[0] >= NAME_THRESHOLD:
        score, mine, theirs = best
        scores.append(round(NAME_WEIGHT * score / 100, 4))
        if mine.casefold() == theirs.casefold():
            reasons.append(f"same name: {mine}")
        else:
            reasons.append(f"names alike: {mine} / {theirs} ({score:.0f}%)")
    return reasons, scores
