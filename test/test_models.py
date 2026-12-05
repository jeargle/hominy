from sqlalchemy import func, select

from hominy.datafile.models import DataFile
from hominy.main.models import Element, Note, Source
from hominy.main.seed import seed
from hominy.organization.models import Organization
from hominy.person.models import Person
from hominy.place.models import Place
from hominy.project.models import Project
from hominy.relationship.models import Relationship
from hominy.webpage.models import Account


def test_seed_data_loads(session):
    seed(session)
    rows = session.execute(select(Element.type, func.count()).group_by(Element.type))
    counts = {element_type: count for element_type, count in rows}
    assert counts == {
        "account": 2,
        "datafile": 1,
        "identifier": 2,
        "organization": 2,
        "person": 2,
        "place": 1,
        "platform": 2,
        "project": 1,
        "relationship": 3,
        "webpage": 3,
    }
    reddit = session.scalar(select(Organization).where(Organization.name == "reddit"))
    assert [n.text for n in reddit.notes] == ["Reddit note 1", "Reddit note 2"]
    assert reddit.outgoing[0].kind == "located_at"
    assert reddit.outgoing[0].to_element.city == "San Francisco"
    assert reddit.platforms[0].accounts[0].identifier.value == "dummy"
    assert reddit.datafiles[0].name == "notes.txt"


def test_element_gets_uuid_and_timestamps(session):
    person = Person(name="a")
    session.add(person)
    session.commit()
    assert person.uuid is not None
    assert person.created_at is not None
    assert person.updated_at is not None


def test_polymorphic_query(session):
    seed(session)
    dummy = session.scalar(select(Element).where(Element.name == "dummy1"))
    assert isinstance(dummy, Person)
    assert len(dummy.accounts) == 2


def test_deleting_person_keeps_accounts_and_drops_notes(session):
    person = Person(name="a")
    person.add_note("note")
    account = Account(name="acct", person=person)
    session.add(account)
    session.commit()

    session.delete(person)
    session.commit()

    assert session.get(Account, account.id).person_id is None
    assert session.scalar(select(func.count()).select_from(Note)) == 0


def test_datafile_links_both_ways(session):
    person = Person(name="a")
    datafile = DataFile(name="f", elements=[person])
    session.add(datafile)
    session.commit()
    assert person.datafiles == [datafile]


def test_deleting_element_deletes_its_relationships(session):
    person = Person(name="a")
    place = Place(name="home")
    link = Relationship(from_element=person, to_element=place, kind="lives_at")
    link.add_note("since 2020")
    link.add_source("https://example.com", confidence=0.5)
    # A relationship about a relationship goes too.
    meta = Relationship(from_element=person, to_element=link, kind="reported")
    session.add_all([link, meta])
    session.commit()

    session.delete(place)
    session.commit()

    assert session.scalars(select(Element.type)).all() == ["person"]
    assert session.scalar(select(func.count()).select_from(Note)) == 0
    assert session.scalar(select(func.count()).select_from(Source)) == 0


def test_project_membership_is_many_to_many(session):
    person = Person(name="a")
    one = Project(name="one", elements=[person])
    two = Project(name="two", elements=[person])
    session.add_all([one, two])
    session.commit()
    assert person.projects == [one, two]

    session.delete(one)
    session.commit()
    session.expire_all()
    assert person.projects == [two]
