"""A small, polite web crawler for mining: from seed URLs, follow links out
to a depth, inside the seeds' domains, and hand back each page fetched.

- ``robots.txt`` is always obeyed (``urllib.robotparser``), with its
  ``Crawl-delay``, and so are ``<meta name="robots" content="nofollow">``
  and ``rel="nofollow"`` links.
- At most ``max_pages`` pages, ``max_depth`` links from a seed, only on the
  seeds' hosts (or the ``domains`` given; a domain includes its subdomains).
- One request per host every ``delay`` seconds (or the Crawl-delay).
- Pages are kept in an on-disk ``Cache``, so crawling again doesn't fetch
  what was fetched recently.

``seed_urls`` finds where to start from the graph: the URLs of the
subjects' webpages and accounts (and their URL identifiers), and
``site_urls`` reads a site list, where ``{}`` stands for a username. Each
page goes through the web page adapter and into a proposal in
``hominy.proposal.api.propose_crawl``. Needs ``uv sync --extra mining``.
"""

import hashlib
import json
import os
import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

from hominy.mining.adapters.web import USER_AGENT, Fetched, fetch

#: Defaults for a crawl.
MAX_DEPTH = 1
MAX_PAGES = 20
DELAY = 1.0
#: The most a crawl may be asked for (by the web API and UI).
PAGE_LIMIT = 200
DEPTH_LIMIT = 3
#: Most redirects followed from one URL.
MAX_REDIRECTS = 5
#: The longest Crawl-delay obeyed; a site asking for more is skipped.
MAX_CRAWL_DELAY = 60.0
#: How long a cached page is used before it's fetched again.
MAX_AGE = timedelta(days=7)
#: Content types worth mining (what the source adapters read).
DOCUMENT_TYPES = {
    "text/html",
    "application/xhtml+xml",
    "text/plain",
    "application/pdf",
    "application/epub+zip",
}
#: Links to files that are never documents aren't followed.
SKIPPED_EXTENSIONS = frozenset(
    {
        ".7z",
        ".avi",
        ".bmp",
        ".css",
        ".dmg",
        ".doc",
        ".docx",
        ".exe",
        ".gif",
        ".gz",
        ".ico",
        ".iso",
        ".jpeg",
        ".jpg",
        ".js",
        ".json",
        ".m4a",
        ".mov",
        ".mp3",
        ".mp4",
        ".mpeg",
        ".ogg",
        ".png",
        ".ppt",
        ".pptx",
        ".rar",
        ".rss",
        ".svg",
        ".tar",
        ".tgz",
        ".tif",
        ".tiff",
        ".wav",
        ".webm",
        ".webp",
        ".woff",
        ".woff2",
        ".xls",
        ".xlsx",
        ".xml",
        ".zip",
    }
)


def cache_dir() -> Path:
    """Where crawled pages are kept: ``HOMINY_CRAWL_CACHE`` (default
    ``crawl-cache``, relative to where you run hominy, like ``files``)."""
    return Path(os.environ.get("HOMINY_CRAWL_CACHE", "crawl-cache"))


#
# URLs
#


def normalize_url(url: str, base: str | None = None) -> str | None:
    """``url`` (relative to ``base``) made absolute and canonical: lowercase
    scheme and host, no default port, no fragment, ``/`` for an empty path.
    None for anything but http and https."""
    try:
        parts = urlsplit(urljoin(base, url.strip()) if base else url.strip())
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not parts.hostname:
        return None
    host = parts.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    if port and port != {"http": 80, "https": 443}[scheme]:
        host = f"{host}:{port}"
    return urlunsplit((scheme, host, parts.path or "/", parts.query, ""))


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def domain_of(url_or_host: str) -> str:
    """The host of a URL (or a host), without ``www.``."""
    host = host_of(url_or_host) if "/" in url_or_host else url_or_host.lower()
    return host.removeprefix("www.")


def in_domains(url: str, domains: Iterable[str]) -> bool:
    """Whether ``url``'s host is one of ``domains`` or under one."""
    host = host_of(url)
    return any(host == d or host.endswith("." + d) for d in domains)


def page_links(html: str | bytes, base: str) -> list[str]:
    """The pages an HTML page links to, normalized, in order and once each;
    none when the page says ``nofollow``. ``rel="nofollow"`` links and links
    to images, scripts and archives are left out."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for meta in soup.find_all("meta", attrs={"name": True, "content": True}):
        name = meta["name"].lower()
        if name in ("robots", "hominy") and "nofollow" in meta["content"].lower():
            return []
    tag = soup.find("base", href=True)
    if tag is not None:
        base = normalize_url(tag["href"], base) or base
    links = []
    for a in soup.find_all(["a", "area"], href=True):
        if "nofollow" in [r.lower() for r in a.get("rel") or []]:
            continue
        url = normalize_url(a["href"], base)
        if url is None:
            continue
        suffix = Path(urlsplit(url).path).suffix.lower()
        if suffix in SKIPPED_EXTENSIONS:
            continue
        links.append(url)
    return list(dict.fromkeys(links))


#
# The cache
#


class Cache:
    """Fetched pages on disk, by URL: ``<dir>/<sha256 of url>.json`` (where
    it ended up, status, content type, when) and ``.body``. A page older
    than ``max_age`` isn't used (``timedelta(0)``: fetch everything again,
    but still keep it)."""

    def __init__(self, directory: str | Path | None = None, max_age=MAX_AGE):
        self.directory = Path(directory) if directory else cache_dir()
        self.max_age = max_age

    def _paths(self, url: str) -> tuple[Path, Path]:
        key = hashlib.sha256(url.encode()).hexdigest()
        folder = self.directory / key[:2]
        return folder / f"{key}.json", folder / f"{key}.body"

    def get(self, url: str) -> Fetched | None:
        meta_path, body_path = self._paths(url)
        try:
            meta = json.loads(meta_path.read_text())
            retrieved_at = datetime.fromisoformat(meta["retrieved_at"])
            if self.max_age is not None and (
                datetime.now(UTC) - retrieved_at >= self.max_age
            ):
                return None
            content = body_path.read_bytes()
        except (OSError, ValueError, KeyError):
            return None
        return Fetched(
            url=meta["url"],
            content=content,
            content_type=meta.get("content_type"),
            retrieved_at=retrieved_at,
            status=meta.get("status", 200),
            location=meta.get("location"),
        )

    def put(self, url: str, fetched: Fetched) -> None:
        meta_path, body_path = self._paths(url)
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta = {
            "requested": url,
            "url": fetched.url,
            "status": fetched.status,
            "content_type": fetched.content_type,
            "retrieved_at": fetched.retrieved_at.isoformat(),
            "location": fetched.location,
        }
        # The body first, so a page with metadata always has its body.
        for path, data in ((body_path, fetched.content), (meta_path, None)):
            tmp = path.with_name(path.name + ".part")
            if data is None:
                tmp.write_text(json.dumps(meta))
            else:
                tmp.write_bytes(data)
            tmp.replace(path)


#
# The crawler
#


@dataclass
class Page:
    """A page the crawl fetched (or read from the cache): ``url`` is where
    it was found, ``fetched.url`` where it ended up after redirects."""

    url: str
    depth: int
    fetched: Fetched
    cached: bool = False
    links: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "url": self.fetched.url,
            "depth": self.depth,
            "status": self.fetched.status,
            "content_type": self.fetched.content_type,
            "cached": self.cached,
        }


@dataclass
class Skipped:
    """A URL the crawl didn't use, and why (robots.txt, an error, not a
    document...)."""

    url: str
    depth: int
    reason: str

    def to_dict(self) -> dict:
        return {"url": self.url, "depth": self.depth, "reason": self.reason}


class Crawler:
    """Crawls from seed URLs, breadth first: ``crawl(seeds)`` yields a
    ``Page`` for each document fetched and a ``Skipped`` for each URL it
    couldn't or wouldn't use, until ``max_pages`` pages.

    ``client`` is an ``httpx2.Client`` (default: one with hominy's user
    agent); ``cache`` a ``Cache`` (or None for no cache). ``clock`` and
    ``sleep`` are for tests."""

    def __init__(
        self,
        *,
        max_depth: int = MAX_DEPTH,
        max_pages: int = MAX_PAGES,
        domains: Iterable[str] | None = None,
        delay: float = DELAY,
        cache: Cache | None = None,
        client=None,
        timeout: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if max_depth < 0 or max_pages < 1 or delay < 0:
            raise ValueError("max_depth and delay can't be negative; max_pages >= 1")
        self.max_depth = max_depth
        self.max_pages = max_pages
        self.domains = {domain_of(d.strip()) for d in domains or () if d.strip()}
        self.delay = delay
        self.cache = cache
        self.client = client
        self._own_client = False
        self.timeout = timeout
        self.clock = clock
        self.sleep = sleep
        self._robots: dict[str, RobotFileParser | None] = {}
        self._last: dict[str, float] = {}
        #: Network requests made (robots.txt included), for the record.
        self.requests = 0

    # Politeness

    def _wait(self, url: str) -> None:
        """Sleep until this host may be asked again."""
        host = host_of(url)
        delay = self.delay
        robots = self._robots.get(_origin(url))
        if robots is not None:
            asked = robots.crawl_delay(USER_AGENT)
            if asked:
                delay = max(delay, float(asked))
        last = self._last.get(host)
        if last is not None:
            wait = last + delay - self.clock()
            if wait > 0:
                self.sleep(wait)
        self._last[host] = self.clock()

    def _robots_for(self, url: str) -> RobotFileParser | None:
        """The parsed robots.txt of ``url``'s site; None when the whole site
        is off limits (robots.txt unreachable, or 401/403/5xx)."""
        origin = _origin(url)
        if origin in self._robots:
            return self._robots[origin]
        robots_url = origin + "/robots.txt"
        parser: RobotFileParser | None = RobotFileParser(robots_url)
        cached = self.cache.get(robots_url) if self.cache else None
        if cached is not None:
            status, text = cached.status, cached.content
        else:
            self._wait(robots_url)
            status, text = self._get_robots(robots_url)
            if self.cache is not None and status is not None and status < 500:
                self.cache.put(
                    robots_url,
                    Fetched(robots_url, text, "text/plain", datetime.now(UTC), status),
                )
        # RFC 9309: a missing robots.txt allows everything; one that can't
        # be read (server error, unreachable) or is forbidden allows nothing.
        if status is None or status >= 500 or status in (401, 403):
            parser = None
        elif status >= 400:
            parser.parse([])
        else:
            parser.parse(text.decode("utf-8", "replace").splitlines())
        self._robots[origin] = parser
        return parser

    def _get_robots(self, url: str) -> tuple[int | None, bytes]:
        import httpx2

        self.requests += 1
        try:
            response = self._client().get(url)
        except httpx2.HTTPError:
            return None, b""
        return response.status_code, response.content[: 512 * 1024]

    def allowed(self, url: str) -> str | None:
        """Why the crawl won't fetch ``url``, or None if it may."""
        if self.domains and not in_domains(url, self.domains):
            return "outside the crawl's domains"
        robots = self._robots_for(url)
        if robots is None:
            return "robots.txt can't be read: the site is off limits"
        if not robots.can_fetch(USER_AGENT, url):
            return "disallowed by robots.txt"
        asked = robots.crawl_delay(USER_AGENT)
        if asked and float(asked) > MAX_CRAWL_DELAY:
            return f"robots.txt asks for {asked}s between requests"
        return None

    # Fetching

    def _client(self):
        if self.client is None:
            import httpx2

            self.client = httpx2.Client(
                follow_redirects=True,
                timeout=self.timeout,
                headers={"User-Agent": USER_AGENT},
            )
            self._own_client = True
        return self.client

    def get(self, url: str) -> tuple[Fetched, bool]:
        """``(fetched, cached)`` for ``url``, without following a redirect:
        from the cache, or fetched (waiting for the host's turn) and cached.
        Raises ``ValueError``."""
        if self.cache is not None:
            cached = self.cache.get(url)
            if cached is not None:
                return cached, True
        self._wait(url)
        self.requests += 1
        fetched = fetch(url, client=self._client(), follow_redirects=False)
        if self.cache is not None:
            self.cache.put(url, fetched)
        return fetched, False

    def follow(self, url: str) -> tuple[Fetched, bool]:
        """``get``, following redirects that the crawl may follow (inside its
        domains, allowed by robots.txt). Raises ``ValueError``."""
        all_cached = True
        for _ in range(MAX_REDIRECTS + 1):
            fetched, cached = self.get(url)
            all_cached = all_cached and cached
            if not (300 <= fetched.status < 400 and fetched.location):
                return fetched, all_cached
            target = normalize_url(fetched.location, fetched.url)
            if target is None:
                raise ValueError(f"redirected to {fetched.location}: not http(s)")
            reason = self.allowed(target)
            if reason:
                raise ValueError(f"redirected to {target}: {reason}")
            url = target
        raise ValueError(f"more than {MAX_REDIRECTS} redirects")

    def crawl(self, seeds: Iterable[str]) -> Iterator[Page | Skipped]:
        queue: deque[tuple[str, int]] = deque()
        seen: set[str] = set()
        for seed in seeds:
            url = normalize_url(seed)
            if url is None:
                yield Skipped(seed, 0, "not an http or https URL")
            elif url not in seen:
                seen.add(url)
                queue.append((url, 0))
        if not self.domains:
            self.domains = {domain_of(url) for url, _ in queue}
        pages = 0
        try:
            while queue and pages < self.max_pages:
                url, depth = queue.popleft()
                reason = self.allowed(url)
                if reason:
                    yield Skipped(url, depth, reason)
                    continue
                try:
                    fetched, cached = self.follow(url)
                except ValueError as e:
                    yield Skipped(url, depth, str(e).removeprefix(f"{url}: "))
                    continue
                final = normalize_url(fetched.url) or url
                if final != url:
                    if final in seen:
                        continue  # a page already crawled under its own URL
                    seen.add(final)
                if fetched.content_type and fetched.content_type not in DOCUMENT_TYPES:
                    yield Skipped(
                        url, depth, f"not a document ({fetched.content_type})"
                    )
                    continue
                links = []
                if depth < self.max_depth and _is_html(fetched):
                    links = page_links(fetched.content, final)
                    for link in links:
                        if link not in seen and in_domains(link, self.domains):
                            seen.add(link)
                            queue.append((link, depth + 1))
                pages += 1
                yield Page(url, depth, fetched, cached, links)
        finally:
            if self._own_client:
                self.client.close()
                self.client = None
                self._own_client = False


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def _is_html(fetched: Fetched) -> bool:
    if fetched.content_type in ("text/html", "application/xhtml+xml"):
        return True
    head = fetched.content[:1024].lstrip().lower()
    return fetched.content_type is None and head.startswith(
        (b"<!doctype html", b"<html")
    )


#
# Where to start
#


def element_urls(element) -> list[str]:
    """The URLs an element stands for: its ``url``, an account's profile
    page (from its platform's ``profile_url`` and its username), a URL
    identifier's value."""
    from hominy.identifier.models import Identifier
    from hominy.webpage.models import Account

    urls = []
    if element.url:
        urls.append(element.url)
    if isinstance(element, Account) and element.platform and element.identifier:
        profile = element.platform.profile_url_for(element.identifier.value)
        if profile:
            urls.append(profile)
    if isinstance(element, Identifier) and element.kind == "url":
        urls.append(element.value)
    return [u for u in dict.fromkeys(urls) if normalize_url(u)]


#: Element types whose URLs seed a crawl.
SEED_TYPES = ("webpage", "account", "identifier")


def seed_urls(session, subjects, project) -> list[str]:
    """Where to start crawling for ``subjects`` (ORM elements): their own
    URLs, and those of the webpages, accounts and URL identifiers linked to
    them in ``project`` (a project subject: all its members')."""
    from hominy.main.api import get_element, request_graph
    from hominy.main.models import Element
    from hominy.project.models import Project

    found: dict[int, Element] = {}
    for subject in subjects:
        if isinstance(subject, Project):
            for member in subject.elements:
                found.setdefault(member.id, member)
            continue
        found.setdefault(subject.id, subject)
        graph = request_graph(
            session, subject.uuid, depth=1, project_uuid=project.uuid, raw=True
        )
        for node in graph["nodes"]:
            if node["type"] in SEED_TYPES:
                element = get_element(session, Element, node["uuid"])
                found.setdefault(element.id, element)
    urls = []
    for element in found.values():
        urls += element_urls(element)
    return list(dict.fromkeys(urls))


def read_sites(text: str) -> list[str]:
    """The entries of a site list: one URL per line, ``#`` starts a
    comment. ``{}`` in a URL stands for a username, as in a platform's
    profile URL."""
    sites = []
    for line in text.splitlines():
        line = line.split(" #", 1)[0].strip()
        if line and not line.startswith("#"):
            sites.append(line)
    return sites


def site_urls(sites: Iterable[str], usernames: Iterable[str]) -> list[str]:
    """Site list entries as URLs: each ``{}`` entry once per username (URL
    quoted), the others as they are."""
    from urllib.parse import quote

    usernames = list(dict.fromkeys(usernames))
    urls = []
    for site in sites:
        if "{}" in site:
            urls += [site.replace("{}", quote(u, safe="")) for u in usernames]
        else:
            urls.append(site)
    return list(dict.fromkeys(urls))
