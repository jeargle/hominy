from sqlalchemy import func, select

from hominy.datafile.models import DataFile
from hominy.main.models import Element, Note
from hominy.main.seed import seed
from hominy.organization.models import Organization
from hominy.person.models import Person
from hominy.webpage.models import Account


def test_seed_data_loads(session):
    seed(session)
    rows = session.execute(select(Element.type, func.count()).group_by(Element.type))
    counts = {element_type: count for element_type, count in rows}
    assert counts == {
        "account": 2,
        "datafile": 1,
        "organization": 2,
        "person": 2,
        "place": 1,
        "webpage": 3,
    }
    reddit = session.scalar(select(Organization).where(Organization.name == "reddit"))
    assert [n.text for n in reddit.notes] == ["Reddit note 1", "Reddit note 2"]
    assert reddit.places[0].city == "San Francisco"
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
