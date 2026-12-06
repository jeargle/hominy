"""Load a small set of sample records (ported from the old test/db1.py).

Usage: ``uv run hominy-seed`` after ``uv run alembic upgrade head``.
"""

from datetime import UTC, date, datetime

from sqlalchemy.orm import Session

from hominy.datafile.models import DataFile
from hominy.identifier.models import Identifier
from hominy.main.api import check_project_rules
from hominy.organization.models import Organization
from hominy.person.models import Person
from hominy.place.models import Place
from hominy.project.models import Project
from hominy.relationship.models import Relationship
from hominy.webpage.models import Account, Platform, Webpage


def seed(session: Session) -> None:
    reddit_address = Place(
        name="reddit HQ",
        country="USA",
        state="CA",
        city="San Francisco",
        street="3rd Street",
        street_number="520",
        postal_code="94107",
    )
    reddit_main = Webpage(name="reddit", url="https://www.reddit.com")
    reddit_user = Webpage(name="reddit user pages", url="https://www.reddit.com/u")
    reddit = Organization(name="reddit", webpage=reddit_main, user_webpage=reddit_user)
    reddit.add_note("Reddit note 1")
    reddit.add_note("Reddit note 2")
    reddit_hq = Relationship(
        from_element=reddit, to_element=reddit_address, kind="located_at"
    )
    reddit_platform = Platform(
        name="reddit",
        url="https://www.reddit.com",
        profile_url="https://www.reddit.com/user/{}",
        organization=reddit,
    )

    freenode_main = Webpage(name="freenode", url="irc://irc.freenode.net")
    freenode = Organization(name="freenode", webpage=freenode_main)
    freenode_platform = Platform(
        name="freenode", url="irc://irc.freenode.net", organization=freenode
    )

    notes_file = DataFile(name="notes.txt", path="/path/to/files")
    notes_file.elements.append(reddit)
    notes_file.add_note("Hey, this is my note!")
    notes_file.add_note("Hey, this is my second note!")

    john = Person(name="John", fullname="John Doe", sex="m")
    dummy = Person(name="dummy1")
    dummy_name = Identifier(kind="username", value="dummy", name="dummy")
    dummy_reddit = Account(
        name="dummy",
        person=dummy,
        platform=reddit_platform,
        identifier=dummy_name,
        url="https://www.reddit.com/user/dummy",
    )
    dummy_reddit.add_source(
        url="https://www.reddit.com/user/dummy",
        retrieved_at=datetime(2016, 1, 1, tzinfo=UTC),
        confidence=0.9,
        description="Profile page",
    )
    dummy_irc = Account(
        name="dummy", person=dummy, platform=freenode_platform, identifier=dummy_name
    )
    dummy_email = Identifier(
        kind="email", value="dummy@example.com", name="dummy@example.com"
    )
    uses_email = Relationship(from_element=dummy, to_element=dummy_email, kind="uses")
    knows = Relationship(
        from_element=john, to_element=dummy, kind="knows", start_date=date(2015, 6, 1)
    )

    case = Project(
        name="sample case",
        description="Sample records from hominy-seed.",
        elements=[
            reddit_address,
            reddit_main,
            reddit_user,
            reddit,
            reddit_platform,
            freenode_main,
            freenode,
            freenode_platform,
            notes_file,
            john,
            dummy,
            dummy_name,
            dummy_reddit,
            dummy_irc,
            dummy_email,
        ],
    )

    session.add_all(
        [
            reddit,
            reddit_hq,
            freenode,
            notes_file,
            john,
            dummy_reddit,
            dummy_irc,
            uses_email,
            knows,
            case,
        ]
    )
    session.flush()
    check_project_rules(session, case.elements)
    session.commit()


def main() -> None:
    from hominy.main.db import SessionLocal

    with SessionLocal() as session:
        seed(session)
    print("Sample data loaded.")


if __name__ == "__main__":
    main()
