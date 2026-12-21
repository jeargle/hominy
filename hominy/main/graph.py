"""The graph of a project, as the graph page shows it (#39, #89).

Nodes are entities: people, organizations, places, events, webpages,
platforms and unknowns. Everything else is an edge or metadata:

- an account is an edge from its owner (person, organization or unknown) to
  its platform (or unknown platform), labelled with its username;
- a relationship to an account is redrawn on the account's ends: "uses" goes
  to the account's platform, labelled "uses <username>"; any other kind goes
  to the account's owner, labelled "<kind> (<username>)";
- identifiers and data files aren't drawn (they are metadata of the elements
  they belong to), nor relationships to them.

This happens where the links are built (``entity_link_rows``), so the walk
itself is a plain breadth-first search and depth 1 from a person shows
everything directly connected to them.

Filters are applied on the server: ``types`` limits the node types walked,
and ``hidden_classes``/``hidden_kinds`` the edges. A kind is in the classes
that list it (relationship classes, #78), or in ``other`` if none does;
account edges are in ``account``. A kind in two classes is hidden only if
both are.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from hominy.main.api import InvalidValueError, get_element, link_rows
from hominy.main.models import Element

#: The node types of the graph, in the order the page lists them.
NODE_TYPES = (
    "person",
    "organization",
    "place",
    "event",
    "webpage",
    "platform",
    "unknown",
)
#: The pseudo-class of account edges, and of kinds in no class.
ACCOUNT = "account"
OTHER = "other"
#: Direct links (not relationships) drawn between entities.
_DIRECT_KINDS = ("run_by", "website", "user_pages")


@dataclass(frozen=True)
class Link:
    """One edge: ``a --kind--> b``. ``element_id`` is the Relationship or
    Account it stands for (None for a direct link); ``label`` is what to
    show on it."""

    a: int
    b: int
    kind: str
    element_id: int | None
    label: str


def kind_classes(session: Session) -> dict[str, frozenset[str]]:
    """The classes of each kind that's in at least one class."""
    from hominy.relationship.api import _kind_classes

    return {k: frozenset(v) for k, v in _kind_classes(session).items()}


def hidden_kind_test(
    session: Session,
    hidden_classes: Iterable[str] = (),
    hidden_kinds: Iterable[str] = (),
):
    """A function telling whether an edge kind is filtered out."""
    hidden_classes = frozenset(hidden_classes)
    hidden_kinds = frozenset(hidden_kinds)
    if not hidden_classes and not hidden_kinds:
        return lambda kind: False
    classes = kind_classes(session)

    def hidden(kind: str) -> bool:
        if kind in hidden_kinds:
            return True
        own = frozenset({ACCOUNT}) if kind == ACCOUNT else classes.get(kind)
        return (own or frozenset({OTHER})) <= hidden_classes

    return hidden


def _accounts(session: Session, ids: list[int] | None) -> dict[int, dict]:
    """Accounts touching ``ids`` (any of their owner or platform columns),
    or all of them: ``{id: {"owners": [...], "platforms": [...], "name"}}``
    with the username as the name where there is one."""
    from hominy.identifier.models import Identifier
    from hominy.webpage.models import Account

    acc = Account.__table__
    ends = (
        acc.c.person_id,
        acc.c.organization_id,
        acc.c.unknown_owner_id,
        acc.c.platform_id,
        acc.c.unknown_platform_id,
    )
    element = Element.__table__
    ident = Identifier.__table__
    stmt = (
        select(acc, element.c.name, ident.c.value)
        .join(element, element.c.id == acc.c.id)
        .outerjoin(ident, ident.c.id == acc.c.identifier_id)
    )
    if ids is not None:
        touching = ends[0].in_(ids)
        for column in ends[1:]:
            touching = touching | column.in_(ids)
        stmt = stmt.where(touching | acc.c.id.in_(ids))
    found = {}
    for row in session.execute(stmt).mappings():
        owners = [
            row[k]
            for k in ("person_id", "organization_id", "unknown_owner_id")
            if row[k] is not None
        ]
        platforms = [
            row[k] for k in ("platform_id", "unknown_platform_id") if row[k] is not None
        ]
        found[row["id"]] = {
            "owners": owners,
            "platforms": platforms,
            "name": row["value"] or row["name"] or "account",
        }
    return found


def entity_link_rows(session: Session, ids: Iterable[int] | None = None) -> list[Link]:
    """The graph's edges between entities (see the module), touching ``ids``
    (all of them without). Ends of any non-entity type are dropped."""
    from hominy.relationship.models import Relationship

    ids = None if ids is None else list(ids)
    wanted = None if ids is None else set(ids)
    accounts = _accounts(session, ids)
    rel = Relationship.__table__
    touch = None if ids is None else ids + list(accounts)
    stmt = select(rel.c.from_id, rel.c.to_id, rel.c.kind, rel.c.id)
    if touch is not None:
        stmt = stmt.where(rel.c.from_id.in_(touch) | rel.c.to_id.in_(touch))
    rel_rows = list(session.execute(stmt))
    # Accounts at the far end of a relationship are needed too.
    far = {x for a, b, _k, _r in rel_rows for x in (a, b)} - set(accounts)
    if far:
        more = _accounts(session, list(far))
        accounts.update({i: v for i, v in more.items() if i in far})
    direct = [r for r in link_rows(session, ids) if r[2] in _DIRECT_KINDS]

    involved = {x for a, b, *_ in rel_rows + direct for x in (a, b)}
    for account in accounts.values():
        involved.update(account["owners"], account["platforms"])
    types = dict(
        session.execute(
            select(Element.id, Element.type).where(Element.id.in_(involved))
        ).all()
    )

    links: list[Link] = []
    for account_id, account in accounts.items():
        for owner in account["owners"]:
            for platform in account["platforms"]:
                links.append(
                    Link(owner, platform, ACCOUNT, account_id, account["name"])
                )
    for a, b, kind, rel_id in rel_rows:
        label = kind.replace("_", " ")
        ends = []
        for end in (a, b):
            if end in accounts:
                account = accounts[end]
                if kind == "uses":
                    ends.append(account["platforms"])
                else:
                    ends.append(account["owners"])
                label = (
                    f"uses {account['name']}"
                    if kind == "uses"
                    else f"{kind.replace('_', ' ')} ({account['name']})"
                )
            else:
                ends.append([end])
        for x in ends[0]:
            for y in ends[1]:
                links.append(Link(x, y, kind, rel_id, label))
    for a, b, kind, _none in direct:
        links.append(Link(a, b, kind, None, kind.replace("_", " ")))

    found = []
    for link in links:
        if link.a == link.b:
            continue
        if types.get(link.a) not in NODE_TYPES or types.get(link.b) not in NODE_TYPES:
            continue
        if wanted is not None and link.a not in wanted and link.b not in wanted:
            continue
        found.append(link)
    return list(dict.fromkeys(found))


def request_graph(
    session: Session,
    uuid: UUID | str,
    depth: int = 1,
    max_nodes: int = 300,
    project_uuid: UUID | str | None = None,
    *,
    types: Iterable[str] | None = None,
    hidden_classes: Iterable[str] = (),
    hidden_kinds: Iterable[str] = (),
    raw: bool = False,
) -> dict:
    """The neighbourhood of an element, as nodes and edges.

    Walks the edges (see the module) out to ``depth`` steps. Relationships
    and accounts are edges and projects are containers, so none of them is
    a node: the graph of a relationship is centered on its ``from`` element,
    and the graph of a project is all of its members and the links between
    them. ``types`` limits the node types (default: all of ``NODE_TYPES``);
    ``hidden_classes`` and ``hidden_kinds`` hide edges. The center is always
    shown: centered on an account, identifier or data file, its first step
    follows its direct links (e.g. an account to its owner and platform).

    With ``raw``, every element type is a node and every link an edge,
    accounts and identifiers included, and the filters are ignored (for
    code that needs everything around an element, such as the crawler).

    A graph stays inside one project (only its members are shown):
    ``project_uuid``, which the center must belong to, or by default the
    center's first project. The graph of a project is that project.

    Returns ``{"center": uuid, "project": uuid or None, "nodes": [...],
    "edges": [...], "truncated": bool}``. Each node has ``uuid``, ``type``,
    ``name`` and ``depth`` (steps from the center; 0 for every member of a
    project graph); each edge has ``source`` and ``target`` (UUIDs),
    ``kind``, ``label`` (what to show on it), ``uuid`` and ``element_type``
    (the Relationship or Account it stands for, or None for a direct link)
    and ``undirected`` (a relationship whose kind has no direction).
    Expansion stops once ``max_nodes`` is reached.
    """
    from hominy.project.models import Project, project_element
    from hominy.relationship.models import Relationship, undirected_kinds

    center = get_element(session, Element, uuid)
    if isinstance(center, Relationship):
        center = center.from_element
    if isinstance(center, Project):
        project = center
    elif project_uuid is not None:
        project = get_element(session, Project, project_uuid)
        if project not in center.projects:
            raise InvalidValueError(
                f"{center.type} {center.name!r} isn't in project {project.name!r}"
            )
    else:
        project = center.projects[0] if center.projects else None

    allowed = None
    if project is not None:
        allowed = set(
            session.scalars(
                select(project_element.c.element_id).where(
                    project_element.c.project_id == project.id
                )
            )
        )

    if raw:
        node_types = None
        hidden = lambda kind: False  # noqa: E731

        def links(frontier):
            return [
                Link(a, b, kind, rel_id, kind.replace("_", " "))
                for a, b, kind, rel_id in link_rows(session, frontier)
            ]
    else:
        node_types = set(NODE_TYPES if types is None else types) & set(NODE_TYPES)
        hidden = hidden_kind_test(session, hidden_classes, hidden_kinds)

        def links(frontier):
            found = entity_link_rows(session, frontier)
            if center.id in frontier and center.type not in NODE_TYPES:
                # A center that isn't an entity: its own direct links.
                found += [
                    Link(a, b, kind, rel_id, kind.replace("_", " "))
                    for a, b, kind, rel_id in link_rows(session, [center.id])
                ]
            return found

    if node_types is not None:
        ids = list(allowed or []) + [center.id]
        types_of = dict(
            session.execute(
                select(Element.id, Element.type).where(Element.id.in_(ids))
            ).all()
        )
    else:
        types_of = {}

    def shown(element_id: int) -> bool:
        if allowed is not None and element_id not in allowed:
            return False
        if node_types is None or element_id == center.id:
            return True
        element_type = types_of.get(element_id)
        if element_type is None:
            element_type = session.scalar(
                select(Element.type).where(Element.id == element_id)
            )
            types_of[element_id] = element_type
        return element_type in node_types

    is_project = isinstance(center, Project)
    if is_project:
        members = sorted(i for i in allowed if shown(i))
        start = members[:max_nodes]
        depths = dict.fromkeys(start, 0)
        truncated = len(members) > max_nodes
        depth = 1  # just collect the links between members
    else:
        depths = {center.id: 0}
        truncated = False
    frontier = set(depths)
    edges: dict[Link, Link] = {}
    for step in range(1, max(depth, 0) + 1):
        if not frontier:
            break
        next_frontier = set()
        for link in links(frontier):
            if hidden(link.kind) or not (shown(link.a) and shown(link.b)):
                continue
            for node in (link.a, link.b):
                if node not in depths:
                    if len(depths) >= max_nodes or is_project:
                        truncated = truncated or not is_project
                        continue
                    depths[node] = step
                    next_frontier.add(node)
            if link.a in depths and link.b in depths:
                edges[link] = link
        frontier = next_frontier

    objs = {
        obj.id: obj
        for obj in session.scalars(select(Element).where(Element.id.in_(depths)))
    }
    backing = {
        i: (u, t)
        for i, u, t in session.execute(
            select(Element.id, Element.uuid, Element.type).where(
                Element.id.in_([e.element_id for e in edges if e.element_id])
            )
        )
    }
    nodes = [
        {
            "uuid": objs[i].uuid,
            "type": objs[i].type,
            "name": objs[i].name,
            "depth": d,
        }
        for i, d in sorted(depths.items(), key=lambda item: (item[1], item[0]))
    ]
    undirected = undirected_kinds(session)
    return {
        "center": center.uuid,
        "project": project.uuid if project is not None else None,
        "nodes": nodes,
        "edges": [
            {
                "source": objs[e.a].uuid,
                "target": objs[e.b].uuid,
                "kind": e.kind,
                "label": e.label,
                "uuid": backing.get(e.element_id, (None, None))[0],
                "element_type": backing.get(e.element_id, (None, None))[1],
                "undirected": (
                    backing.get(e.element_id, (None, None))[1] == "relationship"
                    and e.kind in undirected
                ),
            }
            for e in edges
        ],
        "truncated": truncated,
    }
