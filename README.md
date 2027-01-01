# hominy

Simple OSINT database for people, online accounts, and organizations.

hominy stores **people**, **organizations**, **places**, **events**, **webpages**, online
**platforms** and **accounts**, **identifiers** (emails, phone numbers,
usernames, domains...), **data files** and **projects**, in a SQLite database
behind a JSON API. Any two of these can be linked by a typed, dated
**relationship**, and anything (relationships included) can carry free-text
**notes** and **sources** recording where a fact came from, when, and how far
it's trusted.

## Unknowns

An **unknown** is a placeholder for something you know exists but haven't
identified yet: the owner of an account a username search found, whoever
registered a domain, the man in a photo. It's a target for further searches.
An unknown is an element like any other, usually without a name (it's shown
as `?`, with a hollow, dashed dot): it belongs to projects and can carry
notes, sources and relationships. A relationship kind that takes any of
person, organization, place, event, webpage or platform at one end takes an
unknown there too.

An account's owner or platform can be an unknown (`unknown_owner_uuid`,
`unknown_platform_uuid`), in place of a known one. Importing a Maigret or
Sherlock report without a person gives the accounts of each username one
unknown owner, reused by later imports; importing it again for a person
makes that person the owner, and deletes the unknown if nothing else hangs
off it. For accounts made before, `uv run hominy-unknowns` fills the gaps
the same way (`--dry-run` to count them, `--project <uuid>` for one
project).

Once you know what an unknown is, use the **Resolve** box on its page:
**convert** it to that type, which keeps its ID, UUID, links, notes, sources
and saved graph positions (accounts it stood in for get it as their owner or
platform), or **merge** it into the element it turned out to be. A
conversion that a relationship's kind wouldn't allow (an unknown that is
someone's `parent_of` can't become a place) is refused.

## Events and partial dates

An **event** is something that happened: a meeting, an arrest, a wedding, a
data breach. It has a `start` and, if it lasted and the end is known, an
`end`. Both are *partial dates*: as much as is known, written as the start
of an ISO 8601 date, so `1972`, `1972-06`, `1972-06-17` and
`1972-06-17 02:30` are all valid (a time may end in `Z` or carry a UTC
offset, which is converted to UTC; without either it's local time where the
event happened). Tick **approximate** when the dates are uncertain. An event
can also have no date at all.

People, organizations and places are linked to events by relationships:
`attended`, `participated_in`, `organized`, `witnessed` (to an event),
`occurred_at` (event to place), `sub_event_of` and `led_to` (between
events), and `investigated`, `related_to` and `mentioned_in` as before.
Every detail page other than an event's has a **Timeline**: the events
linked to that element, oldest first, undated last
(`GET /api/elements/<uuid>/timeline`).

## Stack

- Python 3.12+, managed with [uv](https://docs.astral.sh/uv/)
- [FastAPI](https://fastapi.tiangolo.com/) for the API
- [SQLAlchemy 2.0](https://docs.sqlalchemy.org/) models, with
  [Alembic](https://alembic.sqlalchemy.org/) migrations
- SQLite
- pytest and ruff, run in GitHub Actions on every push and pull request

## Setup

Install uv (no Homebrew needed):

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Then, from the repository root:

```sh
uv sync                        # creates .venv and installs Python 3.12 if needed
uv run alembic upgrade head    # creates/updates ./hominy.db
uv run hominy-admin            # creates the admin account (asks for a password)
uv run hominy-seed             # optional: load a few sample records
uv run hominy-example all      # optional: load the example networks
uv run uvicorn hominy.main.app:app --reload
```

Open http://127.0.0.1:8000/ for the web interface, or
http://127.0.0.1:8000/docs for interactive API docs, and log in as `admin`.

Upgrading an existing database from 0.2 (`uv run alembic upgrade head`)
moves place and person links into relationships, turns webpages used by
accounts into platforms, and account names into username identifiers. Copy
`hominy.db` first if you want to keep the old version; downgrading loses the
new data.

The database location comes from `HOMINY_DATABASE_URL`
(default `sqlite:///hominy.db`, relative to where you run the commands).

## Users and logging in

Only known users can use hominy: every page, the API and its docs need a
login (static files and the login page itself don't). Once logged in, a
user sees everything.

- **The admin account** (`admin`) is created by `uv run hominy-admin`, which
  asks for its password (or reads it from standard input with
  `--password-stdin`). Running it again sets a new password, which also
  logs the admin out everywhere: that's the way back in if it's forgotten.
  The admin can't be deleted.
- **Other users** are added by the admin on the **Users** page (`/users`),
  with a username (lowercase letters, digits, `.`, `_`, `-`) and a password
  of at least 8 characters. The admin can also give a user a new password
  or delete them there; both log that user out.
- **Your account** (`/account`, your name in the top bar) changes your own
  password, logging out your other browsers. **Log out** is in the top bar.
- **Logins expire** after `HOMINY_SESSION_MINUTES` (default 60) minutes
  without a request. Each login is a random token in an HTTP-only cookie;
  the database keeps only its SHA-256, and passwords are hashed with scrypt.
- **Scripts using the HTTP API** send HTTP Basic credentials instead
  (`curl -u name:password ...`). An API request without a login gets a 401.
  Python scripts that open `SessionLocal` themselves go straight to the
  database and need no login.

The same functions are in `hominy.user.api`: `create_user`, `authenticate`,
`set_password`, `change_password`, `delete_user`, `set_admin_password`,
`request_users`, and `start_login`/`user_for_token`/`end_login` for logins.

## Web interface

The web interface is server-rendered (Jinja templates) with
[HTMX](https://htmx.org/) for live search and in-place updates. Both HTMX and
[d3](https://d3js.org/) (for the graph) are vendored as single files under
`hominy/ui/static/vendor/`, so there is no Node toolchain or build step, and
nothing is fetched from a CDN.

- **Home** (`/`): the list of projects, each with its description, how
  many of each type it holds, and links to open it, its graph, or add a
  person. Below it, a search across all projects (results say which project
  each match is in).
- **Inside a project** (`/projects/<uuid>/...`): you pick a project and work
  in it. The project page shows counts by type and its members; the top bar
  links to the project's People, Organizations, Places... lists, its graph
  and a search of just that project. Every link stays inside the project,
  forms create records in it, pickers and choices only offer its elements,
  and pages for elements outside it are not found. `/projects/<uuid>/people`
  is the same page as `/people` (all projects), served for one project.
- **Projects**: everything (other than projects and relationships) lives in
  at least one project, and only things in the same project can be linked
  (see [Projects](#projects)). Outside a project, the create form asks which
  project first, and the *Add linked* dialog uses the project of the record
  you're viewing. An element can't leave its only project (delete it
  instead), removing a member that's only in that project deletes it, and a
  project can only be deleted once it's empty.
- **Library pages** (`/people`, `/organizations`, `/places`, `/events`, `/accounts`,
  `/identifiers`, `/platforms`, `/webpages`, `/relationships`, `/projects`,
  `/datafiles`, or under `/projects/<uuid>/`): a table with a live filter,
  50 rows per page.
- **Detail pages** (`/projects/<uuid>/people/<uuid>` etc.): fields, linked
  records, relationships, notes, sources and projects, each editable in
  place. *Add linked* opens a dialog that creates a new person (or other
  record) and links it to the one you're viewing, with a relationship or,
  on a project page, by adding it to the project.
- **Create and edit forms** for every type, also usable without JavaScript.
  When adding a relationship, the kind suggestions only list kinds that fit
  the element's type, and once a kind is typed the element picker only
  offers types that kind allows at the other end.
- **Relationship kinds** (`/relationship-kinds`, linked from the
  Relationships list): every kind with the types it links and how often
  it's used. Add, change or delete custom kinds there.
- **Relationship classes** (`/relationship-classes`): named sets of kinds,
  like "family" (parent_of, married_to...) and "employment" (works_for,
  manages...), which come built in. Classes can overlap and needn't cover
  every kind. Add classes, or change any class's kinds (custom kinds too);
  built-in classes can't be deleted. The Relationships list filters by class.
- **Search** (`/search`) across names and identifier values.
- **Graph** (`/graph/<uuid>`): the connections around an element, inside
  one of its projects (a selector appears if it's in several). The graph of
  a project shows all of its members; projects are never nodes. Nodes are
  entities: people, organizations, places, events, webpages, platforms and
  unknowns. An account is a line from its owner to its platform,
  labelled with its username; identifiers and data files aren't drawn
  (they're listed in the side panel, and on details pages under
  *Identifiers and accounts* and *Data files*, where an identifier whose
  value others share is flagged "N others have this value"). A
  relationship to an account is drawn on the account's ends: "uses" goes to
  its platform (labelled "uses <username>"), any other kind to its owner.
  Click a node to see its details, double-click it to center on it, choose
  how many steps out to show, and turn node types, links and link labels on
  or off. **Links** has a checkbox per relationship class, plus *Other*
  (kinds in no class, and links such as a platform's organization) and
  *Accounts*; the arrow next to one lists its kinds, each with its own
  checkbox. A kind in two classes shows while either class is on. The
  filters are applied by the server, so depth counts steps between the
  nodes shown and a hidden type leaves nothing stranded behind it.
  Dragging a node moves it without changing the center. Shift-click nodes,
  or shift-drag a rectangle around them, to select several: the side panel
  lists them, and dragging one moves them all. Shift-clicking a selected
  node takes it out again, and a plain click on any node selects only that
  one. In the default
  force layout nodes keep arranging themselves; the fixed layout leaves
  every node where it settled or was dropped, and only lays out nodes that
  are newly added (a new center, more depth, a filter turned back on).
  Spacing stretches the layout for dense graphs. Its data comes from
  `GET /api/elements/<uuid>/graph?project=<uuid>`.
  **Saved views** keep a graph as you've arranged it: *Save as new view*
  stores its center, depth, type filters, layout settings and node
  positions under a name (unique in the project). Choosing a view from
  *Saved view* (or from the project page, which lists them) applies it to
  the graph as it is now: nodes and links added since it was saved are
  shown too, laid out around the saved ones, which stay where they were.
  The applied view stays active; after any change (moving a node, a
  filter, the depth, a new center) *Update view* saves the graph into it
  again. Views can be renamed and deleted. `?view=<uuid>` on a graph
  address opens one.

- **Proposals** (`/projects/<uuid>/proposals`): changes to the graph
  found by mining a document or by looking for duplicates, to accept or
  reject before anything changes. On a person, organization, place or event
  (or a project), *Mine a document* takes a file, pasted text or a URL to
  fetch, a mode (*build out* or *evidence only*) and how far around the
  element to look, and opens the new proposal. *Crawl the web* (also on a
  webpage or account) starts from the URLs of the element's webpages and
  accounts, others you give, or a site list, follows links as deep as you
  say, and mines every page into one proposal. *Find duplicates* (on an
  element, a project or the proposals list) proposes merges. The review page
  groups items by the element they're about, each with its confidence and
  the sentences behind it (the matched words marked); accept or reject them
  one by one, accept everything pending above a confidence, reject the
  rest, then *Commit* the accepted ones. See
  [Graph update proposals](#graph-update-proposals).

The pages call the same CRUD functions as the JSON API and scripts.

## Python API

Server-side scripts can use the same CRUD functions the web routes use. Each
takes a session first, commits its changes, and returns plain dicts:

```python
from datetime import UTC, datetime

from hominy.main.db import SessionLocal
from hominy.main.api import create_note, create_source, request_elements
from hominy.identifier.api import create_identifier
from hominy.person.api import create_person, request_people, update_person
from hominy.project.api import add_to_project, create_project
from hominy.relationship.api import create_relationship
from hominy.webpage.api import create_account, create_platform

with SessionLocal() as session:
    case = create_project(session, name="forum case")
    in_case = {"project_uuids": [case["uuid"]]}  # everything goes in a project
    jd = create_person(session, name="jd", fullname="Jane Doe", **in_case)
    update_person(session, jd["uuid"], sex="f")
    create_note(session, jd["uuid"], "Found via forum signature")

    email = create_identifier(session, kind="email", value="JD@example.com", **in_case)
    uses = create_relationship(
        session, from_uuid=jd["uuid"], to_uuid=email["uuid"], kind="uses"
    )
    create_source(
        session,
        uses["uuid"],
        url="https://forum.example.com/post/123",
        retrieved_at=datetime.now(UTC),
        confidence=0.8,
    )

    github = create_platform(
        session,
        name="GitHub",
        url="https://github.com",
        profile_url="https://github.com/{}",
        **in_case,
    )
    create_account(
        session,
        username="jdoe",
        platform_uuid=github["uuid"],
        person_uuid=jd["uuid"],
        **in_case,
    )  # url filled in from profile_url

    other = create_project(session, name="second case")
    add_to_project(session, other["uuid"], jd["uuid"])  # jd is in both now
    print(request_elements(session, identifier="jdoe"))
```

Every type has `create_<x>`, `request_<x>`, `request_<plural>`, `update_<x>`
and `delete_<x>` (e.g. `create_place`, `request_organizations`,
`delete_account`). Missing records raise `hominy.main.api.NotFoundError`,
references to missing or wrong-type elements raise `InvalidReferenceError`,
a duplicate (a second user or project with the same name) raises
`DuplicateError`, and bad values (a missing
required field, an end date before the start date) raise `InvalidValueError`.
Breaking a project rule raises `ProjectRuleError` (a kind of
`InvalidValueError`), and nothing is saved.

### Relationships

A `Relationship` links two elements: `from_uuid`, `to_uuid`, a `kind`
(lowercased, spaces become underscores: `lives_at`, `works_for`,
`parent_of`, `uses`, `knows`...) and optional `start_date`/`end_date`.

Each kind links only certain types of element: a person can be
`married_to` a person but not a place, and an organization is `located_in`
a place, not the other way around. The built-in kinds and the types at each
of their ends are in `KINDS` in `hominy.relationship.kinds`. Custom kinds
are stored in the database, and say which types they link the same way:
`create_relationship_kind(session, "mentors", ["person"], ["person"])`
(`to_types` defaults to `from_types`), `update_relationship_kind` and
`delete_relationship_kind` (only while unused) in `hominy.relationship.api`.
A relationship whose kind isn't built in or custom, or whose ends don't fit
its kind, is refused with `InvalidValueError`. Changing a relationship's
dates or notes doesn't re-check it, so relationships saved before these
rules stay editable.

Some kinds have no direction: `married_to`, `partner_of`, `sibling_of`,
`friend_of`, `knows`, `colleague_of`, `interacts_with` and `related_to`
(`UNDIRECTED_KINDS`), and custom kinds created with `undirected=True` (both
ends then take the same types). Relationships of those
kinds read `undirected: true`, the graph draws them without an arrow, and
it doesn't matter which end is `from`. It's an
element itself, so it can have notes, sources and data files. It isn't a
project member itself: its two ends must share a project. Deleting either end
deletes the relationship.

### Identifiers

An `Identifier` has a `kind` (`email`, `phone`, `username`, `domain`, `ip`,
`url`, or anything else) and a `value`, normalized so the same identifier
always compares equal: emails and domains are lowercased, phone numbers keep
only digits and a leading `+`, usernames lose a leading `@`. Link
identifiers to people or organizations with relationships (`uses`);
accounts point to their username identifier directly.

People never share an identifier node unless there's evidence they share it
on purpose (several people running one Twitter account, a household email).
So `create_identifier` always makes a new node, and
`find_or_create_identifier(session, kind, value, projects, owner=None,
shared=False)` reuses one in those projects only if `owner` (a person,
organization or account) already holds it, or with `shared=True`. Accounts
created with the `username` shortcut follow their owner the same way; give
`identifier_uuid` to share one on purpose. The Maigret and Sherlock
importers use one username node for every account in a report, and reuse it
for the same person on later imports.

Other names of a person or organization (nicknames, maiden or former
names) are `name` identifiers (whitespace collapsed, case kept) that it
`uses`: `add_alias(session, uuid, "Tricky Dick")`, `request_aliases` and
`remove_alias` in `hominy.identifier.api` (REST: `GET`/`POST
/api/elements/{uuid}/aliases`, `DELETE /api/elements/{uuid}/aliases/{alias}`),
and the Aliases box on the Person and Organization pages.
`request_name_list` (`GET /api/elements/{uuid}/names`) gives its name, full
name and aliases.

Two nodes with the same value are candidates for merging:
`request_same_value(session, uuid)` (REST: `GET
/api/identifiers/{uuid}/same-value`) lists the others in the identifier's
projects, and the Identifier page shows them with who holds each.
Another project keeps its own copies.

### Graph

`request_graph(session, uuid, depth=1, project_uuid=None)` in
`hominy.main.api` returns the neighbourhood of an element as `nodes` and
`edges`, as the graph page shows it (see `hominy.main.graph`): entity nodes,
with relationships, accounts (owner to platform) and the direct links
between entities (platform to organization, organization to its webpages)
as edges. `types=[...]` limits the node types, and `hidden_classes=[...]`
(`other`, `account` or a relationship class) and `hidden_kinds=[...]` hide
edges. `raw=True` gives every element and link instead (account to
platform, username, person or organization; data file to elements...),
unfiltered. It stays
inside one project: `project_uuid`, or the element's first project. The graph
of a project is all of its members and the links between them; projects and
relationships are never nodes. Saved graph views live in
`hominy.project.api`: `create_graph_view(session, project_uuid, name=...,
center_uuid=..., depth=..., settings=..., nodes=..., edges=...)`,
`request_graph_views()`, `request_graph_view()`, `update_graph_view()` and
`delete_graph_view()`. `count_elements(session)` and
`request_elements_by_uuid(session, uuids)` are small helpers the web
interface uses too.

### Platforms and accounts

A `Platform` is an online service (reddit, GitHub, an IRC network) with an
optional owning organization and a `profile_url` template such as
`https://github.com/{}`. An `Account` is an identifier on a platform, owned by
a person or an organization. `create_account(..., username="jd")` finds or
creates the username identifier. A `Webpage` is now just a web page.

### Sources (provenance)

`create_source(session, element_uuid, url=..., retrieved_at=..., confidence=...,
datafile_uuid=..., description=..., quote=..., method=...)` records where a
fact came from; `retrieved_at` must be timezone-aware and `confidence` is
between 0 and 1. `quote` is the exact supporting text and `method` how the
fact was obtained (`manual`, `import:maigret`, `mining:regex-email`...). An
element can have any number of sources.

### Projects

A `Project` is a container for an investigation's elements. The rules,
enforced by the CRUD functions (and so by the web pages and HTTP API):

- Every element other than projects and relationships belongs to at least
  one project. Creating one needs `project_uuids`.
- Linked elements (by a relationship or a direct reference, such as an
  account's owner or platform) must share a project: no link leaves a
  project.
- An element can't be removed from its only project; delete it instead.
- A project can only be deleted once it has no members.

Membership is many-to-many (`add_to_project()`/`remove_from_project()`, or
set `element_uuids` on the project, or `project_uuids` on the element), but
an element in several projects is the unusual case: normally each project
has its own copy of a person, place or identifier, with its own UUID.
Platforms and identifiers are matched within a project, never across
projects.

`find_project_rule_violations(session)` lists anything breaking the rules
(empty when all is well). Upgrading an older database puts elements that
were in no project into a new "Miscellaneous" project and logs any links
between elements that share no project, for fixing by hand.

### Search

`request_elements(session, q=, type=, project_uuid=, identifier=)` searches
every type at once. `identifier` matches identifier values and also returns
the accounts using them, the owners of those accounts, and anything linked to
a matching identifier by a relationship.

### Importing Sherlock and Maigret results

```python
from hominy.importer.api import import_maigret, import_sherlock

with SessionLocal() as session:
    with open("reports/report_jdoe_simple.json") as f:  # maigret --json simple
        import_maigret(session, f.read(), project_uuid=case["uuid"])
    with open("jdoe.csv") as f:  # sherlock --csv
        import_sherlock(
            session, f.read(), project_uuid=case["uuid"], person_uuid=jd["uuid"]
        )
    with open("jdoe.txt") as f:  # sherlock's default output
        import_sherlock(session, f.read(), project_uuid=case["uuid"], username="jdoe")
```

Maigret's `simple` and `ndjson` JSON reports and Sherlock's CSV and text
output are supported (Sherlock has no JSON output). Each found account
becomes an Account on a Platform (matched by name within the project,
case-insensitively, or created), with a username Identifier and a Source
naming the tool (`method` `import:maigret` or `import:sherlock`), the profile
URL and the time; all of them go in the project.
Re-importing into the same project reuses existing records and adds a new
Source. `project_uuid` is required; optional arguments: `person_uuid` (owner
for accounts that have none, in the same project), `retrieved_at` and
`confidence`.

### Text mining

`hominy.mining` reads plain text for what it says about one subject (a
person, organization, place or event) with classic NLP, no language models.
It needs the optional `mining` dependencies: `uv sync --extra mining` (spaCy,
its `en_core_web_sm` model, rapidfuzz, phonenumbers and dateparser, and for
the source adapters httpx2, trafilatura, pypdf and BeautifulSoup).

- Mentions of the subject: its name, full name and aliases (`name`
  identifiers) matched exactly with a spaCy PhraseMatcher, nearly with
  rapidfuzz ("John W. Dean"), and by last name alone ("Dean", weak).
- Identifiers: emails, URLs, IP addresses and @handles (regexes), phone
  numbers (phonenumbers), each flagged if the subject already has it.
- People, organizations, places and events (spaCy NER), and dates
  (dateparser), as hominy partial dates: "June 1972" is `1972-06`.
- Relationships of the subject: dependency patterns per relationship kind in
  `hominy/mining/relations.json` ("X worked for Y" is `works_for`, "X is the
  son of Y" is Y `parent_of` X), checked against the types each kind links,
  and a weak `related_to` for other entities named in the same sentence.

Each finding has a score: its extractor's weight (exact identifier 0.9,
dependency pattern 0.6, co-occurrence 0.3...) times match quality. Findings
of the same claim combine as `1 - prod(1 - c)`. `to_source(finding,
document)` gives the `Source` fields (quote, `mining:<extractor>` method,
location) for when findings are saved; nothing is written to the database
yet, apart from the raw file with `--save` (below).

```python
from hominy.mining.document import Document
from hominy.mining.extract import mine_element

with SessionLocal() as session:
    doc = Document(text, url="https://example.org/a", retrieved_at=when)
    result = mine_element(session, jd["uuid"], doc, kinds=["works_for"])
```

From the command line, or `POST /api/mine` with the text as the body:

```sh
uv run hominy-mine --subject <uuid> article.txt
uv run hominy-mine --name "John Dean" --kind works_for --kind married_to - < a.txt
curl -u admin --data-binary @article.txt -H "Content-Type: text/plain" \
    "http://127.0.0.1:8000/api/mine?subject=<uuid>&kind=works_for"
```

Extra rule files (`--rules`, same form as `relations.json`) add patterns,
including for custom kinds.

#### IRC logs, web pages, PDF and EPUB

`hominy.mining.adapters` turns other sources into a `Document`, keeping
where each piece of text came from. The format is detected from the content,
the file name or the content type, or given with `--format` (`format=` in
the API): `text`, `irc`, `html`, `pdf` or `epub`.

- **IRC logs** (irssi, WeeChat, ZNC and other `[time] <nick>` logs): one
  line per message or `/me` action, joins and parts left out, each anchored
  to its nick, time, channel and line in the log. The date and channel come
  from the log or its file name (`#watergate_20240102.log`), or `--date`
  and `--channel`. Every line is a sentence of its own. When a nick is the
  subject (one of its usernames, compared loosely so `jdean_` and
  `jdean|afk` are `jdean`, or a `--nick`), its "I", "me" and "my" are the
  subject, so "i work for Acme" is a `works_for` finding, and its nick
  anywhere in the log is a mention. With `--subject`, the result's
  `speaker_accounts` lists the accounts in the subject's projects that each
  nick may be.
- **Web pages**: `--fetch URL` (or `fetch=true&url=...`) gets the page with
  httpx2, following redirects; a saved `.html` file works too. trafilatura
  picks out the main text (all the visible text when it finds no article)
  and the title, author, site name and the date the page states. A URL that
  turns out to be a PDF or EPUB is read as one.
- **PDF** (pypdf): anchored by page, using the PDF's printed page labels
  ("iv", "12") when it has them, and by chapter from the top-level outline
  entries. Words hyphenated across lines are joined. A scanned PDF has no
  text and needs OCR first.
- **EPUB**: the chapters in reading order, each anchored with its title from
  the table of contents (or its first heading). Read with `zipfile` and
  BeautifulSoup, not EbookLib, whose license is the AGPL.

`--save` (`save=true`) keeps the raw file as a DataFile in the subject's
projects (or `--project`), linked to the subject, and the findings'
`Source` fields point at it. Files go under `HOMINY_FILES_DIR` (default
`files`, relative to where you run hominy), at `<sha256>/<name>`, so the
same file is stored once.

```sh
uv run hominy-mine --subject <uuid> --save '#watergate_20240102.log'
uv run hominy-mine --subject <uuid> --nick johnd --network libera chat.log
uv run hominy-mine --subject <uuid> --fetch https://example.org/about
uv run hominy-mine --subject <uuid> --kind works_for report.pdf
curl -u admin --data-binary @book.epub -H "Content-Type: application/epub+zip" \
    "http://127.0.0.1:8000/api/mine?subject=<uuid>&save=true&filename=book.epub"
```

```python
from hominy.mining.adapters import fetch_document, read_path
from hominy.mining.store import save_datafile

doc, data = read_path("#watergate_20240102.log")
doc.datafile_uuid = save_datafile(
    session, data, "#watergate_20240102.log", project_uuids=[case["uuid"]]
)["uuid"]
result = mine_element(session, jd["uuid"], doc)
doc, fetched = fetch_document("https://example.org/about")
```

### Graph update proposals

A proposal is a list of changes to one project's graph that a person
reviews before they're made. Nothing changes until it's committed.

```python
from hominy.proposal.api import (
    commit_proposal,
    propose_fusion,
    propose_mining,
    set_item_status,
)

doc, _data = read_path("dean.pdf")
proposal = propose_mining(session, doc, [jd["uuid"]], depth=1)
set_item_status(session, proposal["uuid"], "accepted", min_confidence=0.5)
set_item_status(session, proposal["uuid"], "rejected", where_status="pending")
commit_proposal(session, proposal["uuid"])
```

Each item is one operation: `add_element`, `add_relationship`,
`add_source` (evidence for an element or relationship already there),
`update_field` or `merge`, with a confidence and the findings behind it.

- **Mining** (`propose_mining`) mines a document for the subjects and, with
  `depth`, the people, organizations, places and events that many links
  from them (at most 25), parsing it once. In **build-out** mode (the
  default) it proposes the document's mentions as evidence for the subject;
  evidence for the subject's identifiers (on its `uses` relationship) and
  relationships already in the graph, and their start date from a full date
  in the sentence; new relationships to elements of the project the other
  end's name matches (name, full name or alias; exactly, nearly, or a
  person by last name, so "Nixon" is Richard Nixon); new people,
  organizations, places and events otherwise (longest names first, so
  "Nixon" and "Richard Nixon" are one); and an email, phone or handle named
  in a sentence about the subject as a new identifier it `uses` (at 60% of
  the finding's confidence). Co-occurrence alone never adds an element.
  In **evidence** mode it only proposes evidence for relationships between
  the subjects (the subgraph) that already exist.
- **Crawling** (`propose_crawl`) fetches web pages and mines each one as
  above, all into one proposal (only the pages items cite are among its
  documents). Seeds are the URLs given, a site list's entries (`{}` stands
  for each of the subjects' usernames, as in a platform's profile URL) and,
  unless `from_graph=False`, the URLs of the subjects' webpages, accounts
  and URL identifiers; a webpage or account subject is mined for the people
  and organizations it belongs to. The crawler (`hominy.mining.crawl`,
  httpx2 and `urllib.robotparser`) always obeys robots.txt (a site whose
  robots.txt is forbidden or erroring is off limits, as RFC 9309 says), its
  `Crawl-delay` and `nofollow`; follows links `link_depth` deep (default 1),
  breadth first, only on the seeds' hosts (or `domains`, subdomains
  included), for at most `max_pages` pages (default 20); follows a redirect
  only where it could crawl; waits `delay` seconds (default 1) between
  requests to a host; and keeps every response in an on-disk cache
  (`HOMINY_CRAWL_CACHE`, default `crawl-cache`) for a week, so crawling
  again doesn't fetch it. With `save=True` each page an item cites is kept
  as a DataFile. The proposal's `input["crawl"]` records every page
  crawled and every URL skipped, and why.

  ```sh
  uv run hominy-crawl --subject <uuid>
  uv run hominy-crawl --subject <uuid> --sites sites.txt --link-depth 0
  uv run hominy-crawl --subject <uuid> --max-pages 50 --save https://example.org/
  uv run hominy-crawl --dry-run https://example.org/   # only list the pages
  ```
- **Fusion** (`propose_fusion`) proposes merging elements of the same type
  that may be one: identifiers with the same value on *different* nodes
  (email 0.9, phone 0.8, URL 0.7, username 0.6...; a node they both hold is
  not evidence, since sharing one is deliberate) and alike names (half the
  fuzzy score), combined as `1 - prod(1 - c)`. Pairs already linked by a
  relationship, people of different sexes and accounts on different
  platforms are left out; the element with more links is kept.
- **Reviewing**: `set_item_status` accepts, rejects or resets items, by
  position or in bulk (`min_confidence`, `max_confidence`, `where_status`).
  Accepting an item accepts the new elements it needs; rejecting a new
  element rejects what needs it.
- **Committing** (`commit_proposal`) applies the accepted items in one
  transaction: new elements (in the proposal's project), field updates,
  relationships, sources, then merges. Each finding becomes a `Source` (its
  sentence as the quote, `mining:<extractor>` as the method, the document's
  URL, data file and retrieval time; at most the 5 surest per item). If any
  item fails, nothing is applied and that item gets an `error`. The proposal
  closes once nothing is pending or accepted.

`merge_elements(session, keep, drop)` (`hominy.main.merge`) merges two
elements of the same type on its own: `drop`'s relationships (with links
between the two dropped and duplicates folded, their notes and sources
kept), notes, sources, data files, projects and references (an account's
owner, say) move to `keep`, empty fields are filled from it, and it is
deleted. A person's or organization's other names become aliases, and
identifiers of the same value that only `keep` now holds are merged too. A
merge commit leaves a note on `keep` saying what was merged and why.

## HTTP API overview

Each element type has the same CRUD endpoints:

| Type          | Path                  |
|---------------|-----------------------|
| Person        | `/api/people`         |
| Organization  | `/api/organizations`  |
| Place         | `/api/places`         |
| Event         | `/api/events`         |
| Unknown       | `/api/unknowns`       |
| Webpage       | `/api/webpages`       |
| Platform      | `/api/platforms`      |
| Account       | `/api/accounts`       |
| Identifier    | `/api/identifiers`    |
| Relationship  | `/api/relationships`  |
| Project       | `/api/projects`       |
| DataFile      | `/api/datafiles`      |

- `GET /api/<type>?q=<name substring>&limit=&offset=` lists
- `POST /api/<type>` creates
- `GET`, `PATCH`, `DELETE /api/<type>/<uuid>` read, partially update, delete

Links between elements are given as UUIDs, e.g. `person_uuid` on an account or
`from_uuid`/`to_uuid` on a relationship. Creating anything other than a
project or relationship needs `project_uuids` (a list with at least one
project). A change that breaks a project rule gets a 422 response that says
which. `GET /api/relationships` also takes
`element=<uuid>`, `kind=` and `class=`; `GET /api/identifiers` takes `kind=`.
`GET /api/relationships/kinds` lists every relationship kind (built in and
custom) with its `from_types` and `to_types`; `POST` there adds a custom
kind, and `GET`/`PATCH`/`DELETE /api/relationships/kinds/<name>` read,
change or delete one. A relationship whose kind doesn't allow its end
types gets a 422 response. `GET /api/relationships/classes` lists the
relationship classes with their `kinds`; `POST` there adds one
(`{"name", "kinds", "description"}`), and
`GET`/`PATCH`/`DELETE /api/relationships/classes/<name>` read, change or
delete one.

Also:

- `GET /api/elements?q=&type=&project=&identifier=` searches all elements
- `GET /api/elements/<uuid>` returns any element's common fields
- `GET /api/elements/<uuid>/graph?depth=1&project=<uuid>` returns the nodes
  and edges around an element inside one project, as the graph page shows
  them (entities, with accounts as edges); for a project, all of its
  members. `types=person,organization`, `hide_classes=family,account` and
  `hide_kinds=works_for` filter it; `raw=true` gives every element and link
- `GET /api/elements/<uuid>/metadata?project=<uuid>` lists an element's
  identifiers (with how many others share each value), accounts (owned, or
  linked by a relationship, with their platforms) and data files
- `GET`/`POST /api/projects/<uuid>/views` lists or saves a project's graph
  views; `GET`/`PATCH`/`DELETE /api/projects/<uuid>/views/<view uuid>`
  reads, updates (any fields: rename, or save the graph again) or deletes
  one
- `GET`/`POST /api/elements/<uuid>/notes` lists or adds notes;
  `PATCH`/`DELETE /api/notes/<id>` edits or removes one
- `GET`/`POST /api/elements/<uuid>/sources` lists or adds sources;
  `GET`/`PATCH`/`DELETE /api/sources/<id>` reads, edits or removes one
- `PUT`/`DELETE /api/datafiles/<uuid>/elements/<element uuid>` links or unlinks
  a data file and an element
- `PUT`/`DELETE /api/projects/<uuid>/elements/<element uuid>` adds or removes a
  project member (removing an element from its only project is refused;
  deleting a project that still has members is too)
- `POST /api/import/maigret` and `POST /api/import/sherlock` import a report
  sent as the request body, with `project` (required), `person`, `retrieved_at`,
  `confidence` (and, for Sherlock text output, `username`) as query
  parameters:

  ```sh
  curl -u admin --data-binary @report_jdoe_simple.json \
      "http://127.0.0.1:8000/api/import/maigret?project=<uuid>"
  ```
- `POST /api/elements/<uuid>/merge` with `{"drop_uuid": ...}` merges
  another element into this one (an unknown merged with a known element is
  converted to its type first)
- `POST /api/unknowns/<uuid>/convert` with `{"type": "person", "values":
  {...}}` turns an unknown into a known type in place
- `POST /api/proposals/mine?subject=<uuid>&mode=build-out&depth=1` mines a
  file (sent and described as for `POST /api/mine`) into a proposal;
  `POST /api/proposals/crawl` with `{"subjects": [...], "seeds": [...],
  "sites": [...], "link_depth": 1, "max_pages": 20}` crawls into one;
  `POST /api/proposals/fusion?project=<uuid>` (or `subject=`) proposes
  merges; `GET /api/proposals?project=&status=` lists proposals and
  `GET`/`DELETE /api/proposals/<uuid>` reads or deletes one;
  `POST /api/proposals/<uuid>/items` sets the status of items in bulk
  (`{"status": "accepted", "min_confidence": 0.5}`),
  `PATCH /api/proposals/<uuid>/items/<position>` of one, and
  `POST /api/proposals/<uuid>/commit` applies the accepted ones

## Layout

Each entity type has its own package with `models.py` (SQLAlchemy),
`schemas.py` (Pydantic), `api.py` (Python CRUD functions) and `app.py`
(FastAPI routes, which are thin wrappers around `api.py`):

```
hominy/
  main/          app, database, Element, Note and Source models, shared API
                 code, search, merge.py (merging elements)
  person/        Person
  place/         Place
  event/         Event, timelines
  unknown/       Unknown placeholders, converting them, hominy-unknowns
  organization/  Organization
  webpage/       Webpage, Platform, Account
  identifier/    Identifier
  relationship/  Relationship
  project/       Project
  datafile/      DataFile
  importer/      Sherlock and Maigret import (api.py, app.py; no models)
  mining/        text mining (no models): extract.py, relations.json,
                 adapters/ (IRC, web, PDF, EPUB), store.py (DataFiles),
                 crawl.py (web crawler), hominy-mine (cli.py),
                 hominy-crawl (crawl_cli.py), POST /api/mine (app.py)
  proposal/      graph update proposals: Proposal and ProposalItem models,
                 build.py (from mining), fusion.py (duplicates), api.py
                 (review and commit), app.py (/api/proposals)
  user/          users, logins, login pages (web.py), hominy-admin (cli.py)
  ui/            web interface: app.py (page routes), proposals.py,
                 types.py, forms.py, templates/,
                 static/ (CSS, graph.js, graph-labels.js,
                 graph-selection.js, vendored HTMX and d3)
examples/        example data sets (fictional networks), see examples/README.md
migrations/      Alembic migrations
test/            pytest suite
```

## Development

```sh
uv run pytest                  # tests
uv run ruff check .            # lint
uv run ruff format .           # format
```

After changing any `hominy/*/models.py`, create and review a migration:

```sh
uv run alembic revision --autogenerate -m "describe the change"
uv run alembic upgrade head
```

A test checks that the migrations match the models, so CI fails if one is
missing.

## Roadmap

1. Modernized backend — #31
2. Data model rework for OSINT: relationships, identifiers, provenance,
   projects — #32
3. Server-rendered UI with Jinja and HTMX (this version) — #33
