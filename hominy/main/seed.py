"""Load a small set of sample records (ported from the old test/db1.py).

Usage: ``uv run hominy-seed`` after ``uv run alembic upgrade head``.
"""

from sqlalchemy.orm import Session

from hominy.datafile.models import DataFile
from hominy.organization.models import Organization
from hominy.person.models import Person
from hominy.place.models import Place
from hominy.webpage.models import Account, Webpage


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
    reddit = Organization(
        name="reddit",
        webpage=reddit_main,
        user_webpage=reddit_user,
        places=[reddit_address],
    )
    reddit.add_note("Reddit note 1")
    reddit.add_note("Reddit note 2")

    freenode_main = Webpage(name="freenode", url="irc://irc.freenode.net")
    freenode = Organization(name="freenode", webpage=freenode_main)

    notes_file = DataFile(name="notes.txt", path="/path/to/files")
    notes_file.elements.append(reddit)
    notes_file.add_note("Hey, this is my note!")
    notes_file.add_note("Hey, this is my second note!")

    john = Person(name="John", fullname="John Doe", sex="m")
    dummy = Person(name="dummy1")
    dummy_reddit = Account(
        name="dummy", person=dummy, organization=reddit, webpage=reddit_user
    )
    dummy_irc = Account(name="dummy", person=dummy, organization=freenode)

    session.add_all([reddit, freenode, notes_file, john, dummy_reddit, dummy_irc])
    session.commit()


def main() -> None:
    from hominy.main.db import SessionLocal

    with SessionLocal() as session:
        seed(session)
    print("Sample data loaded.")


if __name__ == "__main__":
    main()
