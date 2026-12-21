"""Relationship kinds and the element types each one can link.

A ``Kind`` names the types allowed at its ``from`` end, the types allowed at
its ``to`` end, and whether it has a direction. A person can be
``married_to`` a person, not a place; an organization is ``located_in`` a
place, not the other way around.

``KINDS`` holds the built-in kinds. Custom kinds are stored in the database
(``RelationshipKind`` rows, managed through ``hominy.relationship.api``) and
say which types they link just the same. Every relationship's kind must be
one or the other, and must allow the types of its two ends.

The functions here are pure: those that need the custom kinds too take a
``rules`` mapping (``hominy.relationship.api.kind_rules(session)``).
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

PERSON = frozenset({"person"})
ORGANIZATION = frozenset({"organization"})
PLACE = frozenset({"place"})
WEBPAGE = frozenset({"webpage"})
EVENT = frozenset({"event"})
#: People and organizations: those who act, own, use...
AGENTS = PERSON | ORGANIZATION
#: Online things.
ONLINE = frozenset({"account", "platform", "webpage"})
#: Every type a relationship can link (projects and relationships can't be).
ANY = frozenset(
    {
        "person",
        "organization",
        "place",
        "event",
        "account",
        "identifier",
        "platform",
        "webpage",
        "datafile",
    }
)


#: The entity types (#39). An Unknown (#88) stands for one of them, so it can
#: be at any end that takes at least one entity type.
ENTITIES = frozenset(
    {"person", "organization", "place", "event", "webpage", "platform"}
)
UNKNOWN = "unknown"


def with_unknown(types: frozenset[str]) -> frozenset[str]:
    """``types``, plus Unknown if they include an entity type."""
    return types | {UNKNOWN} if types & ENTITIES else types


@dataclass(frozen=True)
class Kind:
    """``from_types --kind--> to_types``. An undirected kind reads the same
    both ways, so its two ends take the same types."""

    name: str
    from_types: frozenset[str]
    to_types: frozenset[str]
    undirected: bool = False
    builtin: bool = True
    description: str | None = None

    def allows(self, from_type: str, to_type: str) -> bool:
        return from_type in self.end_types("from") and to_type in self.end_types("to")

    def end_types(self, end: str) -> frozenset[str]:
        """The types allowed at one end, ``"from"`` or ``"to"``: those the
        kind names, plus Unknown wherever an entity type is allowed."""
        return with_unknown(self.from_types if end == "from" else self.to_types)


def _undirected(name: str, types: frozenset[str]) -> Kind:
    return Kind(name, types, types, undirected=True)


_KINDS = [
    # People and those close to them. Undirected: "A married_to B" says the
    # same as "B married_to A".
    _undirected("married_to", PERSON),
    _undirected("partner_of", PERSON),
    _undirected("sibling_of", PERSON),
    _undirected("friend_of", PERSON),
    _undirected("knows", PERSON),
    _undirected("colleague_of", PERSON),
    _undirected("interacts_with", AGENTS | frozenset({"account"})),
    _undirected("related_to", ANY),
    Kind("parent_of", PERSON, PERSON),
    Kind("manages", PERSON, AGENTS),
    Kind("recruited", AGENTS, PERSON),
    Kind("fired", AGENTS, PERSON),
    Kind("directed", AGENTS, AGENTS),
    Kind("pardoned_by", PERSON, PERSON),
    Kind("source_for", AGENTS, AGENTS),
    # Organizations.
    Kind("member_of", AGENTS, ORGANIZATION),
    Kind("works_for", PERSON, AGENTS),
    Kind("head_of", PERSON, ORGANIZATION),
    Kind("board_member_of", PERSON, ORGANIZATION),
    Kind("founded", AGENTS, ORGANIZATION),
    Kind("studied_at", PERSON, ORGANIZATION),
    Kind("part_of", ORGANIZATION, ORGANIZATION),
    Kind("invested_in", AGENTS, ORGANIZATION),
    Kind("owns", AGENTS, ANY - PERSON - EVENT),
    Kind("investigated", AGENTS, AGENTS | EVENT),
    Kind("targeted", AGENTS, AGENTS),
    Kind("testified_to", PERSON, ORGANIZATION),
    Kind("convicted_by", AGENTS, ORGANIZATION),
    Kind("ruled_against", ORGANIZATION, AGENTS),
    # Places.
    Kind("lives_at", PERSON, PLACE),
    Kind("lived_in", PERSON, PLACE),
    Kind("born_in", PERSON, PLACE),
    Kind("buried_at", PERSON, PLACE),
    Kind("worships_at", PERSON, PLACE),
    Kind("visited", PERSON, PLACE),
    Kind("arrested_at", PERSON, PLACE),
    Kind("discovered", PERSON, PLACE),
    Kind("monarch_of", PERSON, PLACE),
    Kind("located_at", ORGANIZATION | PLACE, PLACE),
    Kind("located_in", ORGANIZATION | PLACE, PLACE),
    # Events.
    Kind("attended", PERSON, EVENT),
    Kind("participated_in", AGENTS, EVENT),
    Kind("organized", AGENTS, EVENT),
    Kind("witnessed", PERSON, EVENT),
    Kind("occurred_at", EVENT, PLACE),
    Kind("sub_event_of", EVENT, EVENT),
    Kind("led_to", EVENT, EVENT),
    # Online.
    Kind("uses", AGENTS, frozenset({"identifier", "account", "platform"})),
    Kind("links_to", ONLINE, ONLINE),
    Kind("mentioned_in", ANY - frozenset({"datafile"}), WEBPAGE),
]

KINDS: dict[str, Kind] = {k.name: k for k in _KINDS}

#: Kinds with no direction: "A married_to B" says the same as "B married_to A".
UNDIRECTED_KINDS = frozenset(k.name for k in _KINDS if k.undirected)


#: Built-in relationship classes: named sets of kinds, by name, each with its
#: description and kinds. They are stored in the database like custom classes
#: (added when the ``relationship_class`` table is made), so their kinds can
#: change, but they can't be deleted.
BUILTIN_CLASSES: dict[str, tuple[str, tuple[str, ...]]] = {
    "family": (
        "Parents, children, spouses, partners and siblings.",
        ("married_to", "parent_of", "partner_of", "sibling_of"),
    ),
    "employment": (
        "Who works for, manages, hires or fires whom.",
        (
            "board_member_of",
            "colleague_of",
            "fired",
            "head_of",
            "manages",
            "recruited",
            "works_for",
        ),
    ),
}


def clean_kind(kind: str) -> str:
    """``"Works For "`` -> ``"works_for"``."""
    return kind.strip().lower().replace(" ", "_")


def is_undirected(kind: str | None) -> bool:
    """Whether a built-in kind has no direction (custom kinds:
    ``Relationship.undirected`` or ``api.undirected_kinds``)."""
    return kind in UNDIRECTED_KINDS


def kind_error(
    rule: Kind | None, kind: str, from_type: str, to_type: str
) -> str | None:
    """Why ``from_type --kind--> to_type`` isn't allowed (``rule`` is the
    kind's ``Kind``, None if there's no such kind), or None if it is."""
    if rule is None:
        return (
            f"unknown relationship kind {kind!r}: add it as a custom kind first, "
            "saying which types it links"
        )
    if rule.allows(from_type, to_type):
        return None
    if rule.undirected:
        return f"{kind} links {_types(rule.from_types)} to each other"
    return (
        f"{kind} goes from {_types(rule.from_types)} "
        f"to {_types(rule.to_types)}, not from a {from_type} to a {to_type}"
    )


def _types(types: Iterable[str]) -> str:
    names = sorted(types)
    if set(names) == ANY:
        return "any elements"
    if len(names) == 1:
        return f"a {names[0]}"
    return "a " + ", ".join(names[:-1]) + f" or {names[-1]}"


def kinds_for(
    rules: Mapping[str, Kind], this_type: str, other_type: str | None = None
) -> list[dict]:
    """Kinds an element of ``this_type`` can take part in (with
    ``other_type`` at the other end, if given): one entry per kind and
    direction, ``{"kind", "direction", "undirected"}``, where direction
    ``"from"`` means this --kind--> other. Undirected kinds appear once.
    Sorted by kind."""
    found = []
    for rule in sorted(rules.values(), key=lambda r: r.name):
        for direction in ("from", "to"):
            this_end = rule.end_types(direction)
            other_end = rule.end_types("to" if direction == "from" else "from")
            if this_type in this_end and (
                other_type is None or other_type in other_end
            ):
                found.append(
                    {
                        "kind": rule.name,
                        "direction": direction,
                        "undirected": rule.undirected,
                    }
                )
                if rule.undirected:
                    break
    return found


def kind_names_for(
    rules: Mapping[str, Kind], this_type: str, other_type: str | None = None
) -> list[str]:
    """Names of the kinds ``this_type`` can take part in, sorted."""
    return sorted({k["kind"] for k in kinds_for(rules, this_type, other_type)})


def check_types(types: Iterable[str]) -> frozenset[str]:
    """Validate a list of element types for a kind's end."""
    found = frozenset(t.strip().lower() for t in types if t and t.strip())
    if not found:
        raise ValueError("choose at least one type for each end")
    unknown = found - ANY
    if unknown:
        raise ValueError(
            f"not types a relationship can link: {', '.join(sorted(unknown))} "
            f"(choose from {', '.join(sorted(ANY))})"
        )
    return found
