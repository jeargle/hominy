# Example data sets

Fictional networks for trying out the web interface and working out graph
views (#39). Every person, organization, webpage, email address and phone
number here is made up. Platforms are real sites, but the usernames on them
are invented; any match with a real account is coincidence.

| Data set   | What it's for |
|------------|---------------|
| `family`   | The Brennans: four generations, marriages, a divorce and remarriage, a long-term partner, in-laws, where everyone lived, parishes and an employer. Family trees and person-place views. |
| `online`   | Tess Moreland: several accounts on the same platforms (three on reddit, two on TikTok), the same username on several sites, her blog, YouTube channel and newsletter, a business, a household email shared with her partner, and an account whose owner is unknown. Account, platform and webpage views. |
| `company`  | Larkspur Analytics: founders, managers, people leaving for other employers and cities, an investor, a university and friendships. Work and place views over time. |

Load them into the database at `HOMINY_DATABASE_URL` (by default
`./hominy.db`), after `uv run alembic upgrade head`:

```sh
uv run hominy-example            # list the data sets
uv run hominy-example family     # load one
uv run hominy-example all        # load all of them
```

Each data set becomes its own project ("Example: ..."), so you can open
the project page and its graph. Loading the same one twice is refused.
Places, organizations and platforms with the same name are shared between
data sets (Chicago appears in two), and so are identical identifiers.

From Python, `hominy.importer.api.import_dataset(session, data)` loads a
data set in this format; see its docstring.

## Relationship kinds used

The kinds are free text in hominy. These data sets stick to a small
vocabulary, grouped here by the kind of graph view that would use them:

| Group    | Kinds (direction: from → to) |
|----------|------------------------------|
| Family   | `parent_of` (parent → child), `married_to`, `partner_of` (end date for a divorce or separation) |
| Social   | `friend_of`, `knows` |
| Work     | `works_for` (person → organization, job title in the description), `manages` (person → person), `founded`, `owns`, `board_member_of`, `invested_in`, `studied_at` |
| Groups   | `member_of` (person → church, club, guild...) |
| Places   | `born_in`, `lived_in` (person → place), `located_in` (organization or place → place) |
| Online   | `uses` (person or organization → identifier), `links_to` (account → webpage), `interacts_with` (account → account), `mentioned_in` (person → webpage) |

Siblings, grandparents and in-laws aren't stored: they follow from
`parent_of` and `married_to`. Accounts point to their owner and platform
directly rather than through relationships.
