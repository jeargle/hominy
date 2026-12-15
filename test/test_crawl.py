"""The web crawler (hominy.mining.crawl) and crawling into proposals. Every
request goes to an httpx2 MockTransport; tests that need an optional
library are skipped without the ``mining`` extra."""

import pytest

from hominy.mining import crawl
from hominy.mining.crawl import (
    Cache,
    Crawler,
    Page,
    Skipped,
    normalize_url,
    read_sites,
    site_urls,
)

httpx2 = pytest.importorskip("httpx2")
pytest.importorskip("bs4")


def test_normalize_url():
    assert normalize_url("HTTP://Example.ORG") == "http://example.org/"
    assert normalize_url("https://a.org:443/x?q=1#frag") == "https://a.org/x?q=1"
    assert normalize_url("http://a.org:8080/x") == "http://a.org:8080/x"
    assert normalize_url("../b", "https://a.org/x/y/z") == "https://a.org/x/b"
    assert normalize_url("mailto:a@b.org") is None
    assert normalize_url("javascript:void(0)") is None
    assert normalize_url("http://[::1]:99/") == "http://[::1]:99/"


def test_page_links():
    html = """<html><head><base href="https://a.org/blog/"></head><body>
    <a href="post1">one</a> <a href="post1#c">again</a>
    <a href="/about" rel="nofollow">about</a>
    <a href="pic.JPG">picture</a> <a href="report.pdf">report</a>
    <a href="mailto:x@a.org">mail</a> <a href="https://b.org/">b</a>
    </body></html>"""
    assert crawl.page_links(html, "https://a.org/") == [
        "https://a.org/blog/post1",
        "https://a.org/blog/report.pdf",
        "https://b.org/",
    ]
    nofollow = '<meta name="robots" content="noindex, nofollow"><a href="/x">x</a>'
    assert crawl.page_links(nofollow, "https://a.org/") == []


def test_sites():
    sites = read_sites(
        "# accounts\nhttps://github.com/{}\n\n  https://a.org/about  # home\n"
        "https://a.org/page#top\n"
    )
    assert sites == [
        "https://github.com/{}",
        "https://a.org/about",
        "https://a.org/page#top",
    ]
    assert site_urls(sites, ["jdean", "j dean", "jdean"]) == [
        "https://github.com/jdean",
        "https://github.com/j%20dean",
        "https://a.org/about",
        "https://a.org/page#top",
    ]


#
# A small fake web
#


def page(title: str, body: str, links=()) -> str:
    anchors = " ".join(f'<a href="{href}">{href}</a>' for href in links)
    return (
        f"<!doctype html><html><head><title>{title}</title></head>"
        f"<body><article><h1>{title}</h1><p>{body}</p>{anchors}</article></body></html>"
    )


SITE = {
    "https://acme.example/robots.txt": (
        200,
        "text/plain",
        "User-agent: *\nDisallow: /private\nCrawl-delay: 2\n",
    ),
    "https://acme.example/": (
        200,
        "text/html",
        page(
            "Acme",
            "Welcome to Acme.",
            ["/team", "/private/x", "https://other.example/", "/logo.png", "/feed"],
        ),
    ),
    "https://acme.example/team": (
        200,
        "text/html",
        page("Team", "John Dean works for Acme Corporation.", ["/team/deep"]),
    ),
    "https://acme.example/team/deep": (200, "text/html", page("Deep", "Deep.")),
    "https://acme.example/feed": (200, "application/octet-stream", "binary"),
    "https://acme.example/old": (301, None, "https://other.example/landing"),
    "https://acme.example/moved": (302, None, "/team"),
    "https://down.example/robots.txt": (503, "text/plain", ""),
    "https://none.example/robots.txt": (404, "text/plain", ""),
    "https://none.example/": (200, "text/html", page("None", "No robots file.")),
}


class FakeWeb:
    def __init__(self, site=SITE):
        self.site = site
        self.requests: list[str] = []

    def handler(self, request):
        url = str(request.url)
        self.requests.append(url)
        assert "hominy" in request.headers["user-agent"]
        if url not in self.site:
            return httpx2.Response(404, text="not found")
        status, content_type, body = self.site[url]
        if status in (301, 302):
            return httpx2.Response(status, headers={"Location": body})
        headers = {"Content-Type": content_type} if content_type else {}
        return httpx2.Response(status, text=body, headers=headers)

    def client(self):
        return httpx2.Client(
            transport=httpx2.MockTransport(self.handler),
            follow_redirects=True,
            headers={"User-Agent": crawl.USER_AGENT},
        )


class Clock:
    """A clock that only moves when the crawler sleeps."""

    def __init__(self):
        self.now = 100.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(round(seconds, 3))
        self.now += seconds


def make_crawler(web, tmp_path=None, **options):
    clock = Clock()
    crawler = Crawler(
        client=web.client(),
        cache=Cache(tmp_path) if tmp_path else None,
        clock=clock,
        sleep=clock.sleep,
        **options,
    )
    return crawler, clock


def split(results):
    pages = [r for r in results if isinstance(r, Page)]
    skipped = {r.url: r.reason for r in results if isinstance(r, Skipped)}
    return pages, skipped


def test_crawl_limits_and_politeness():
    web = FakeWeb()
    crawler, clock = make_crawler(web, max_depth=1)
    pages, skipped = split(list(crawler.crawl(["https://acme.example"])))
    assert [p.fetched.url for p in pages] == [
        "https://acme.example/",
        "https://acme.example/team",
    ]
    assert [p.depth for p in pages] == [0, 1]
    assert skipped["https://acme.example/private/x"] == "disallowed by robots.txt"
    assert skipped["https://acme.example/feed"].startswith("not a document")
    # Off-site links, images and links past the depth aren't followed.
    assert not any("other.example" in u or "logo" in u or "deep" in u for u in skipped)
    assert "https://acme.example/team/deep" not in web.requests
    # robots.txt's Crawl-delay of 2s (more than the 1s default) between requests.
    assert clock.sleeps == [2.0, 2.0, 2.0]
    assert crawler.requests == len(web.requests) == 4

    crawler, _ = make_crawler(FakeWeb(), max_depth=3, max_pages=2)
    pages, _ = split(list(crawler.crawl(["https://acme.example/"])))
    assert len(pages) == 2


def test_crawl_robots_rules_and_redirects():
    web = FakeWeb()
    crawler, _ = make_crawler(web, max_depth=0)
    seeds = [
        "https://down.example/",
        "https://none.example/",
        "https://acme.example/old",
        "https://acme.example/moved",
        "ftp://acme.example/",
    ]
    pages, skipped = split(list(crawler.crawl(seeds)))
    assert [(p.url, p.fetched.url) for p in pages] == [
        ("https://none.example/", "https://none.example/"),
        ("https://acme.example/moved", "https://acme.example/team"),
    ]
    assert "off limits" in skipped["https://down.example/"]
    assert "https://down.example/" not in web.requests  # never asked
    assert not any("other.example" in u for u in web.requests)  # not followed
    assert skipped["https://acme.example/old"].startswith(
        "redirected to https://other.example/landing"
    )
    assert skipped["ftp://acme.example/"] == "not an http or https URL"

    # Only the domains given.
    crawler, _ = make_crawler(FakeWeb(), domains=["www.none.example"])
    pages, skipped = split(list(crawler.crawl(["https://acme.example/"])))
    assert not pages
    assert skipped["https://acme.example/"] == "outside the crawl's domains"


def test_crawl_cache(tmp_path):
    web = FakeWeb()
    crawler, _ = make_crawler(web, tmp_path)
    first, _ = split(list(crawler.crawl(["https://acme.example/"])))
    fetched = len(web.requests)
    assert fetched == 4 and not any(p.cached for p in first)

    crawler, clock = make_crawler(web, tmp_path)
    again, _ = split(list(crawler.crawl(["https://acme.example/"])))
    assert len(web.requests) == fetched  # all from the cache, robots.txt too
    assert crawler.requests == 0 and clock.sleeps == []
    assert all(p.cached for p in again)
    assert [p.fetched.content for p in again] == [p.fetched.content for p in first]

    from datetime import timedelta

    crawler = Crawler(
        client=web.client(),
        cache=Cache(tmp_path, max_age=timedelta(0)),
        delay=0,
    )
    list(crawler.crawl(["https://acme.example/"]))
    assert len(web.requests) == 2 * fetched


def test_seed_urls(session, project):
    from hominy.identifier.api import create_identifier
    from hominy.person.api import create_person
    from hominy.relationship.api import create_relationship
    from hominy.webpage.api import create_account, create_platform, create_webpage

    dean = create_person(session, name="John Dean", project_uuids=[project])
    github = create_platform(
        session,
        name="GitHub",
        profile_url="https://github.com/{}",
        project_uuids=[project],
    )
    create_account(
        session,
        name="jdean on GitHub",
        username="jdean",
        platform_uuid=github["uuid"],
        person_uuid=dean["uuid"],
        project_uuids=[project],
    )
    home = create_webpage(
        session,
        name="Dean's blog",
        url="https://dean.example/",
        project_uuids=[project],
    )
    create_relationship(
        session, from_uuid=dean["uuid"], to_uuid=home["uuid"], kind="owns"
    )
    url = create_identifier(
        session, kind="url", value="https://acme.example/dean", project_uuids=[project]
    )
    create_relationship(
        session, from_uuid=dean["uuid"], to_uuid=url["uuid"], kind="uses"
    )
    create_webpage(  # not linked to Dean
        session, name="Elsewhere", url="https://else.example/", project_uuids=[project]
    )

    from hominy.main.api import get_element
    from hominy.main.models import Element
    from hominy.project.models import Project

    p = get_element(session, Project, project)
    subject = get_element(session, Element, dean["uuid"])
    assert sorted(crawl.seed_urls(session, [subject], p)) == [
        "https://acme.example/dean",
        "https://dean.example/",
        "https://github.com/jdean",
    ]
    assert "https://else.example/" in crawl.seed_urls(session, [p], p)


#
# Crawling into proposals
#


@pytest.fixture(scope="module")
def nlp():
    pytest.importorskip("spacy")
    pytest.importorskip("trafilatura")
    from hominy.mining.nlp import MiningUnavailable, load_nlp

    try:
        return load_nlp()
    except MiningUnavailable as e:
        pytest.skip(str(e))


BLOG = {
    "https://dean.example/robots.txt": (200, "text/plain", "User-agent: *\n"),
    "https://dean.example/": (
        200,
        "text/html",
        page(
            "Welcome",
            "Hello, this is my blog about law and history.",
            ["/about", "/recipes"],
        ),
    ),
    "https://dean.example/about": (
        200,
        "text/html",
        page(
            "About John Dean",
            "John Dean worked for Richard Nixon at the White House. "
            "John Dean married Maureen Kane in October 1972.",
        ),
    ),
    "https://dean.example/recipes": (
        200,
        "text/html",
        page("Recipes", "Soup is made with water and vegetables."),
    ),
}


def _dean(session, project):
    from hominy.organization.api import create_organization
    from hominy.person.api import create_person
    from hominy.relationship.api import create_relationship
    from hominy.webpage.api import create_webpage

    dean = create_person(session, name="John Dean", project_uuids=[project])
    create_person(session, name="Richard Nixon", project_uuids=[project])
    create_organization(session, name="White House", project_uuids=[project])
    blog = create_webpage(
        session,
        name="Dean's blog",
        url="https://dean.example/",
        project_uuids=[project],
    )
    create_relationship(
        session, from_uuid=dean["uuid"], to_uuid=blog["uuid"], kind="owns"
    )
    return dean, blog


def test_propose_crawl(nlp, session, project, tmp_path, monkeypatch):
    from hominy.datafile.api import request_datafile
    from hominy.main.api import InvalidValueError
    from hominy.proposal.api import propose_crawl

    monkeypatch.setenv("HOMINY_FILES_DIR", str(tmp_path / "files"))
    dean, blog = _dean(session, project)
    web = FakeWeb(BLOG)
    crawler, _ = make_crawler(web, tmp_path / "cache")
    proposal = propose_crawl(
        session, [dean["uuid"]], crawler=crawler, save=True, nlp=nlp
    )
    summaries = {i["summary"] for i in proposal["items"]}
    assert "John Dean works_for Richard Nixon" in summaries
    assert "John Dean married_to Maureen Kane (new)" in summaries
    crawled = proposal["input"]["crawl"]
    assert crawled["seeds"] == ["https://dean.example/"]  # from the blog
    assert [p["url"] for p in crawled["pages"]] == [
        "https://dean.example/",
        "https://dean.example/about",
        "https://dean.example/recipes",
    ]
    # Only the page that says something is a document, and kept.
    assert [d["url"] for d in proposal["documents"]] == ["https://dean.example/about"]
    assert crawled["saved"] == 1
    datafile = request_datafile(session, proposal["documents"][0]["datafile_uuid"])
    assert datafile["url"] == "https://dean.example/about"
    assert proposal["title"] == "Crawl of dean.example: John Dean"

    # A webpage subject mines for its owner; from the cache this time.
    web.requests.clear()
    crawler, _ = make_crawler(web, tmp_path / "cache", max_depth=0)
    proposal = propose_crawl(
        session,
        [blog["uuid"]],
        seeds=["https://dean.example/about"],
        from_graph=False,
        crawler=crawler,
        nlp=nlp,
    )
    assert proposal["input"]["mined"] == [str(dean["uuid"])]
    assert len(proposal["items"]) > 0 and web.requests == []

    with pytest.raises(InvalidValueError, match="nowhere to start"):
        propose_crawl(session, [dean["uuid"]], from_graph=False, nlp=nlp)
    with pytest.raises(InvalidValueError, match="usernames"):
        propose_crawl(session, [dean["uuid"]], sites=["https://github.com/{}"], nlp=nlp)
    crawler, _ = make_crawler(FakeWeb(BLOG), max_depth=0)
    with pytest.raises(InvalidValueError, match="no page could be crawled"):
        propose_crawl(
            session,
            [dean["uuid"]],
            seeds=["https://dean.example/missing"],
            from_graph=False,
            crawler=crawler,
            nlp=nlp,
        )


def test_crawl_api_and_cli(nlp, client, session, project, tmp_path, monkeypatch):
    monkeypatch.setenv("HOMINY_CRAWL_CACHE", str(tmp_path / "cache"))
    web = FakeWeb(BLOG)
    monkeypatch.setattr(Crawler, "_client", lambda self: web.client())
    monkeypatch.setattr(Crawler, "_wait", lambda self, url: None)
    dean, _ = _dean(session, project)

    r = client.post(
        "/api/proposals/crawl",
        json={"subjects": [str(dean["uuid"])], "link_depth": 1, "mode": "build-out"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert len(body["input"]["crawl"]["pages"]) == 3
    assert any(
        i["summary"] == "John Dean works_for Richard Nixon" for i in body["items"]
    )
    r = client.post("/api/proposals/crawl", json={"subjects": [], "seeds": []})
    assert r.status_code == 422
    r = client.post(
        "/api/proposals/crawl",
        json={"subjects": [str(dean["uuid"])], "from_graph": False},
    )
    assert r.status_code == 422 and "nowhere to start" in r.text

    # The web page: a dialog from the element, then the review page.
    page_url = f"/projects/{project}/proposals/crawl"
    r = client.get(f"{page_url}?subject={dean['uuid']}")
    assert r.status_code == 200 and "Crawl the web" in r.text
    assert "https://dean.example/" in r.text  # the seeds it found
    r = client.post(
        page_url,
        data={
            "subject": str(dean["uuid"]),
            "seeds": "https://dean.example/about",
            "link_depth": "0",
            "max_pages": "5",
            "mode": "build-out",
        },
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text
    review = client.get(r.headers["location"])
    assert "Maureen Kane" in review.text and "dean.example/about" in review.text
    assert "Crawl: 1 page read" in review.text
    r = client.post(
        page_url,
        data={"subject": str(dean["uuid"]), "seeds": "", "mode": "build-out"},
    )
    assert r.status_code == 422 and "nowhere to start" in r.text

    # The command line, with --dry-run (no database needed).
    import json

    from hominy.mining import crawl_cli

    sites = tmp_path / "sites.txt"
    sites.write_text("# a list\nhttps://dean.example/recipes\n")
    monkeypatch.setattr(
        crawl_cli, "_run", lambda *a: pytest.fail("--dry-run with no subject")
    )
    out = tmp_path / "out.json"
    import contextlib

    with out.open("w") as f, contextlib.redirect_stdout(f):
        code = crawl_cli.main(
            [
                "--dry-run",
                "--link-depth",
                "0",
                "--sites",
                str(sites),
                "https://dean.example/",
            ]
        )
    assert code == 0
    result = json.loads(out.read_text())
    assert [p["url"] for p in result["pages"]] == [
        "https://dean.example/",
        "https://dean.example/recipes",
    ]
    with pytest.raises(SystemExit):
        crawl_cli.main(["https://dean.example/"])  # no --subject
