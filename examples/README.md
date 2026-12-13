# Example data sets

Networks for trying out the web interface and working out graph views
(#39).

`family`, `online` and `company` are fictional: every person, organization,
webpage, email address and phone number in them is made up. Platforms are
real sites, but the usernames on them are invented; any match with a real
account is coincidence.

`royals` and `watergate` are real, public history. They were compiled by
Claude from general knowledge, not from research, so some dates may be off:
each person links a Wikipedia article as its source, and those are the place
to check before relying on a fact.

| Data set   | What it's for |
|------------|---------------|
| `family`   | The Brennans: four generations, marriages, a divorce and remarriage, a long-term partner, in-laws, where everyone lived, parishes and an employer. Family trees and person-place views. |
| `online`   | Tess Moreland: several accounts on the same platforms (three on reddit, two on TikTok), the same username on several sites, her blog, YouTube channel and newsletter, a business, a household email shared with her partner, and an account whose owner is unknown. Account, platform and webpage views. |
| `company`  | Larkspur Analytics: founders, managers, people leaving for other employers and cities, an investor, a university and friendships. Work and place views over time. |
| `royals`   | The House of Windsor from George V to today: four generations of marriages and divorces, reigns, homes, birthplaces, burials, and church membership (denominations as organizations, church buildings as places). A large family tree. |
| `watergate` | The Watergate scandal: the White House, the re-election campaign, the burglars, the Washington Post, investigators, prosecutors and judges; jobs with dates, chains of command, arrests, testimony and convictions. Work and organization views; the key events (break-ins, hearings, the Saturday Night Massacre, the resignation) as Event elements, linked to who took part and where, plus older events stored as dated relationships. |

Load them into the database at `HOMINY_DATABASE_URL` (by default
`./hominy.db`), after `uv run alembic upgrade head`:

```sh
uv run hominy-example            # list the data sets
uv run hominy-example family     # load one
uv run hominy-example all        # load all of them
```

Each data set becomes its own project ("Example: ..."), so you can open
the project page and its graph. Loading the same one twice is refused.
Each project has its own copy of everything in it: Chicago appears in two
data sets, so there are two Chicago places, one in each project. Each
identifier in a data set is its own node; accounts with the same username
and owner share one.

From Python, `hominy.importer.api.import_dataset(session, data)` loads a
data set in this format; see its docstring. A data set can define custom
relationship kinds in a `kinds` list (`name`, `from_types`, `to_types`,
`undirected`); any not in the database yet are added.

## Relationship kinds used

Every kind used here is built in (`hominy.relationship.kinds`), with the
element types each end allows. Grouped by the kind of graph view that would
use them:

| Group    | Kinds (direction: from → to) |
|----------|------------------------------|
| Family   | `parent_of` (parent → child), `married_to`, `partner_of` (end date for a divorce or separation) |
| Social   | `friend_of`, `knows`, `colleague_of` |
| Work     | `works_for` (person → organization, job title in the description), `head_of`, `manages` (person → person), `founded`, `owns`, `board_member_of`, `invested_in`, `studied_at`, `part_of` (organization → organization), `monarch_of` |
| Groups   | `member_of` (person → church, club, guild, unit...) |
| Places   | `born_in`, `lived_in` (person → place), `located_in` (organization or place → place), `worships_at`, `buried_at`, `visited` |
| Online   | `uses` (person or organization → identifier), `links_to` (account → webpage), `interacts_with` (account → account), `mentioned_in` (person → webpage) |
| Events   | `arrested_at`, `discovered`, `targeted`, `directed`, `recruited`, `source_for`, `investigated`, `testified_to`, `fired`, `pardoned_by`, `convicted_by`, `ruled_against` (Watergate; a dated relationship stands in for an event until there's an Event type) |

Weddings, burials and the like are stored as a dated relationship with the
place in the description or as its own relationship (`buried_at`). Siblings,
grandparents and in-laws aren't stored: they follow from
`parent_of` and `married_to`. Accounts point to their owner and platform
directly rather than through relationships.
