"""Find job openings, score each one against your CV and rank them.

Sources (all public APIs that allow automated access):
- Greenhouse, Lever and Ashby: the job boards many tech companies use. You add
  the companies you care about to a watchlist; no key needed.
- Remotive: remote jobs across many companies; no key needed.
- Adzuna: broad search across the US (and other countries) with a free key
  (ADZUNA_APP_ID / ADZUNA_APP_KEY). Adzuna returns short snippets, so its
  scores are rougher.

LinkedIn and Indeed are not included: their terms forbid automated scraping.
"""

from __future__ import annotations

import html
import logging
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Iterable
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from .errors import FetchError, InvalidInputError
from .matcher import score_match

log = logging.getLogger(__name__)

BOARDS = ("greenhouse", "lever", "ashby")
PAGE_SIZE = 20
CACHE_SECONDS = 30 * 60
MAX_TEXT = 15_000
TIMEOUT = 20.0
_SLUG = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")
_TAGS = re.compile(r"<[^>]+>")


@dataclass
class JobResult:
    source: str
    company: str
    title: str
    url: str
    location: str = ""
    remote: bool = False
    posted_at: str | None = None
    text: str = ""
    score: int | None = None
    matched: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    summary: str = ""

    def to_dict(self, with_text: bool = False) -> dict[str, Any]:
        data = asdict(self)
        if not with_text:
            data.pop("text")
        return data


def html_to_text(raw: str | None) -> str:
    if not raw:
        return ""
    raw = html.unescape(raw)  # Greenhouse sends escaped HTML
    text = BeautifulSoup(raw, "html.parser").get_text("\n")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()[:MAX_TEXT]


def _iso_from_ms(ms: Any) -> str | None:
    try:
        return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).isoformat(timespec="seconds")
    except (TypeError, ValueError, OSError):
        return None


def _looks_remote(*parts: str | None) -> bool:
    return any(p and "remote" in p.lower() for p in parts)


# ---------------------------------------------------------------- parsers ---
# Each turns one source's JSON into JobResults. Kept separate from the HTTP
# calls so they can be tested with sample data.

def parse_greenhouse(data: dict, company: str) -> list[JobResult]:
    jobs = []
    for j in data.get("jobs", []):
        loc = (j.get("location") or {}).get("name") or ""
        jobs.append(JobResult(
            source="greenhouse", company=j.get("company_name") or company, title=j.get("title") or "",
            url=j.get("absolute_url") or "", location=loc, remote=_looks_remote(loc),
            posted_at=j.get("first_published") or j.get("updated_at"), text=html_to_text(j.get("content")),
        ))
    return jobs


def parse_lever(data: list, company: str) -> list[JobResult]:
    jobs = []
    for j in data if isinstance(data, list) else []:
        cats = j.get("categories") or {}
        loc = cats.get("location") or ", ".join(cats.get("allLocations") or [])
        parts = [j.get("descriptionPlain") or html_to_text(j.get("description"))]
        for lst in j.get("lists") or []:
            parts.append(f"{lst.get('text', '')}\n{html_to_text(lst.get('content'))}")
        parts.append(j.get("additionalPlain") or "")
        jobs.append(JobResult(
            source="lever", company=company, title=j.get("text") or "", url=j.get("hostedUrl") or "",
            location=loc, remote=j.get("workplaceType") == "remote" or _looks_remote(loc),
            posted_at=_iso_from_ms(j.get("createdAt")), text="\n".join(p for p in parts if p)[:MAX_TEXT],
        ))
    return jobs


def parse_ashby(data: dict, company: str) -> list[JobResult]:
    jobs = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        loc = j.get("location") or ""
        jobs.append(JobResult(
            source="ashby", company=company, title=j.get("title") or "", url=j.get("jobUrl") or "",
            location=loc, remote=bool(j.get("isRemote")) or _looks_remote(loc),
            posted_at=j.get("publishedAt"),
            text=(j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")))[:MAX_TEXT],
        ))
    return jobs


def parse_remotive(data: dict) -> list[JobResult]:
    jobs = []
    for j in data.get("jobs", []):
        tags = ", ".join(j.get("tags") or [])
        jobs.append(JobResult(
            source="remotive", company=j.get("company_name") or "", title=j.get("title") or "",
            url=j.get("url") or "", location=j.get("candidate_required_location") or "Remote",
            remote=True, posted_at=j.get("publication_date"),
            text=(html_to_text(j.get("description")) + ("\n" + tags if tags else ""))[:MAX_TEXT],
        ))
    return jobs


def parse_adzuna(data: dict) -> list[JobResult]:
    jobs = []
    for j in data.get("results", []):
        loc = (j.get("location") or {}).get("display_name") or ""
        title = html_to_text(j.get("title"))
        jobs.append(JobResult(
            source="adzuna", company=(j.get("company") or {}).get("display_name") or "",
            title=title, url=j.get("redirect_url") or "", location=loc,
            remote=_looks_remote(loc, title), posted_at=j.get("created"),
            text=html_to_text(j.get("description")),
        ))
    return jobs


# ------------------------------------------------------------ watchlist ---

def parse_board_link(value: str) -> tuple[str, str] | None:
    """Turn a careers-page link into (board, slug), e.g. jobs.lever.co/acme -> ('lever', 'acme')."""
    if "://" not in value:
        value = "https://" + value
    p = urlparse(value)
    host = (p.hostname or "").lower()
    parts = [x for x in p.path.split("/") if x]
    if host in ("boards.greenhouse.io", "job-boards.greenhouse.io", "boards-api.greenhouse.io"):
        if parts and parts[0] == "v1" and len(parts) >= 3:
            return "greenhouse", parts[2].lower()
        return ("greenhouse", parts[0].lower()) if parts else None
    if host in ("jobs.lever.co", "api.lever.co"):
        if parts and parts[0] == "v0" and len(parts) >= 3:
            return "lever", parts[2].lower()
        return ("lever", parts[0].lower()) if parts else None
    if host in ("jobs.ashbyhq.com", "api.ashbyhq.com"):
        return ("ashby", parts[-1].lower()) if parts else None
    return None


def check_slug(slug: str) -> str:
    slug = (slug or "").strip().lower()
    if not _SLUG.match(slug):
        raise InvalidInputError("That doesn't look like a company's job board name.")
    return slug


# --------------------------------------------------------------- client ---

class JobSearch:
    """Fetches sources in parallel, filters, scores and ranks, and pages results."""

    def __init__(self, get_json: Callable[[str, dict | None], Any] | None = None,
                 adzuna_id: str | None = None, adzuna_key: str | None = None,
                 adzuna_country: str = "us"):
        self._get_json = get_json or self._http_get_json
        self.adzuna_id, self.adzuna_key, self.adzuna_country = adzuna_id, adzuna_key, adzuna_country
        self._cache: dict[str, tuple[float, Any]] = {}
        self._results: dict[str, tuple[float, list[JobResult]]] = {}
        self._lock = threading.Lock()

    @property
    def has_adzuna(self) -> bool:
        return bool(self.adzuna_id and self.adzuna_key)

    @staticmethod
    def _http_get_json(url: str, params: dict | None = None) -> Any:
        headers = {"User-Agent": "JobHuntAssistant/0.1 (personal job search)"}
        try:
            with httpx.Client(timeout=TIMEOUT, follow_redirects=True, headers=headers) as client:
                res = client.get(url, params=params)
        except httpx.HTTPError as exc:
            raise FetchError(f"couldn't connect ({exc.__class__.__name__}: {exc})") from exc
        if res.status_code == 404:
            raise FetchError("not found")
        if res.status_code >= 400:
            raise FetchError(f"HTTP {res.status_code}")
        return res.json()

    def _cached(self, key: str, fetch: Callable[[], Any]) -> Any:
        # Source responses are cached so "Show 20 more" and repeat searches don't re-download.
        now = time.time()
        with self._lock:
            hit = self._cache.get(key)
            if hit and now - hit[0] < CACHE_SECONDS:
                return hit[1]
        value = fetch()
        with self._lock:
            self._cache[key] = (now, value)
        return value

    # -- one company board
    def fetch_board(self, board: str, slug: str, company: str | None = None) -> list[JobResult]:
        slug = check_slug(slug)
        name = company or slug.replace("-", " ").title()
        if board == "greenhouse":
            data = self._cached(f"gh:{slug}", lambda: self._get_json(
                f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", {"content": "true"}))
            return parse_greenhouse(data, name)
        if board == "lever":
            data = self._cached(f"lv:{slug}", lambda: self._get_json(
                f"https://api.lever.co/v0/postings/{slug}", {"mode": "json"}))
            return parse_lever(data, name)
        if board == "ashby":
            data = self._cached(f"ab:{slug}", lambda: self._get_json(
                f"https://api.ashbyhq.com/posting-api/job-board/{slug}", None))
            return parse_ashby(data, name)
        raise InvalidInputError(f"Unknown job board '{board}'.")

    def detect_board(self, value: str) -> dict[str, Any]:
        """Work out where a company posts jobs, from a careers link or a name."""
        value = (value or "").strip()
        if not value:
            raise InvalidInputError("Type a company name or paste its careers page link.")
        link = parse_board_link(value) if ("/" in value or "." in value) else None
        if link:
            candidates = [link]
        else:
            slug = re.sub(r"[^a-z0-9]+", "", value.lower())
            candidates = [(b, slug) for b in BOARDS]
        network_errors: list[str] = []
        for board, slug in candidates:
            try:
                jobs = self.fetch_board(board, slug)
            except FetchError as exc:
                if str(exc) != "not found":
                    network_errors.append(f"{board}: {exc}")
                log.info("No %s board for %s (%s)", board, slug, exc)
                continue
            except Exception as exc:  # network, SSL, bad JSON...
                network_errors.append(f"{board}: {exc.__class__.__name__}: {exc}")
                log.warning("Looking up %s on %s failed: %r", slug, board, exc)
                continue
            if not link:
                name = value if value != value.lower() else value.title()
            elif board == "greenhouse" and jobs:
                name = jobs[0].company
            else:
                name = slug.replace("-", " ").title()
            return {"board": board, "slug": slug, "name": name, "open_jobs": len(jobs)}
        if len(network_errors) == len(candidates):
            raise FetchError(
                f"Couldn't reach the job boards to look up '{value}' ({network_errors[0]}). "
                "Check your internet connection; antivirus or a VPN can also block the app.")
        raise InvalidInputError(
            f"'{value}' doesn't post jobs on Greenhouse, Lever or Ashby, the boards this app can read. "
            "Big companies like Google, Microsoft or Amazon use their own sites. If the company uses one of these "
            "boards under another name, open one of its job pages and paste that link here."
        )

    # -- remote and broad sources
    def fetch_remotive(self, query: str) -> list[JobResult]:
        data = self._cached(f"rm:{query}", lambda: self._get_json(
            "https://remotive.com/api/remote-jobs", {"search": query, "limit": 200}))
        return parse_remotive(data)

    def fetch_adzuna(self, query: str, location: str, pages: int = 2) -> list[JobResult]:
        results: list[JobResult] = []
        for page in range(1, pages + 1):
            params = {"app_id": self.adzuna_id, "app_key": self.adzuna_key, "what": query,
                      "results_per_page": 50, "content-type": "application/json"}
            if location and location.lower() != "remote":
                params["where"] = location
            url = f"https://api.adzuna.com/v1/api/jobs/{self.adzuna_country}/search/{page}"
            data = self._cached(f"az:{query}:{location}:{page}", lambda: self._get_json(url, params))
            results += parse_adzuna(data)
        return results

    # -- the main entry point
    def search(self, cv_text: str, query: str, location: str = "", remote_only: bool = False,
               companies: Iterable[dict] = (), sources: Iterable[str] = ("companies", "remotive", "adzuna"),
               exclude_urls: Iterable[str] = ()) -> dict[str, Any]:
        query = (query or "").strip()
        if not query:
            raise InvalidInputError("Type what kind of job you're looking for, e.g. 'python backend'.")
        sources = set(sources)
        tasks: list[tuple[str, Callable[[], list[JobResult]]]] = []
        if "companies" in sources:
            for c in companies:
                tasks.append((c["name"], lambda c=c: self.fetch_board(c["board"], c["slug"], c["name"])))
        if "remotive" in sources:
            tasks.append(("Remotive", lambda: self.fetch_remotive(query)))
        if "adzuna" in sources and self.has_adzuna:
            tasks.append(("Adzuna", lambda: self.fetch_adzuna(query, location)))
        if not tasks:
            raise InvalidInputError("Add companies to your watchlist or turn on a job source first.")

        found: list[JobResult] = []
        problems: list[str] = []
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = [(name, pool.submit(fn)) for name, fn in tasks]
            for name, fut in futures:
                try:
                    found += fut.result()
                except Exception as exc:  # one broken source shouldn't sink the search
                    log.warning("Search source %s failed: %s", name, exc)
                    problems.append(f"{name}: {exc}")

        if not found and problems and len(problems) == len(tasks):
            raise FetchError("Couldn't reach any job source (" + problems[0] + "). Check your internet "
                             "connection; antivirus or a VPN can also block the app.")

        excluded = {u for u in exclude_urls if u}
        seen: set[str] = set()
        ranked: list[JobResult] = []
        for job in found:
            if not job.url or job.url in seen or job.url in excluded or not job.title:
                continue
            if not matches_query(job, query) or not matches_location(job, location, remote_only):
                continue
            seen.add(job.url)
            try:
                m = score_match(cv_text, job.text or job.title)
                job.score, job.matched, job.missing, job.summary = m.score, m.matched, m.missing, m.summary
            except InvalidInputError:
                job.score = None
            ranked.append(job)

        ranked.sort(key=lambda j: (j.score or 0, title_hits(j, query), j.posted_at or ""), reverse=True)
        log.info("Search %r in %r: %d jobs from sources, %d after filters, problems: %s",
                 query, location, len(found), len(ranked), problems or "none")
        search_id = uuid.uuid4().hex[:12]
        with self._lock:
            now = time.time()
            self._results = {k: v for k, v in self._results.items() if now - v[0] < CACHE_SECONDS}
            self._results[search_id] = (now, ranked)
        page = self.page(search_id, 0)
        page["problems"] = problems
        page["sources_used"] = [name for name, _ in tasks]
        return page

    def page(self, search_id: str, offset: int = 0, limit: int = PAGE_SIZE) -> dict[str, Any]:
        with self._lock:
            entry = self._results.get(search_id)
        if not entry:
            raise InvalidInputError("These results have expired. Run the search again.")
        ranked = entry[1]
        offset = max(0, int(offset))
        chunk = ranked[offset: offset + limit]
        return {"search_id": search_id, "total": len(ranked), "offset": offset,
                "jobs": [j.to_dict() for j in chunk], "has_more": offset + limit < len(ranked)}

    def get_result(self, search_id: str, url: str) -> JobResult:
        with self._lock:
            entry = self._results.get(search_id)
        if entry:
            for job in entry[1]:
                if job.url == url:
                    return job
        raise InvalidInputError("That result has expired. Run the search again.")


def _terms(query: str) -> list[str]:
    return [t for t in re.split(r"[\s,]+", query.lower()) if t]


def title_hits(job: JobResult, query: str) -> int:
    title = job.title.lower()
    return sum(t in title for t in _terms(query))


def matches_query(job: JobResult, query: str) -> bool:
    """Any search word in the title, or every search word somewhere in the posting."""
    terms = _terms(query)
    if not terms:
        return True
    if title_hits(job, query):
        return True
    hay = f"{job.title}\n{job.text}".lower()
    return all(t in hay for t in terms)


# Remote jobs often name a region instead of a country: a job open to "Europe" or
# "Worldwide" counts for someone searching "Netherlands".
EVERYWHERE = ("worldwide", "anywhere", "global", "international")
REGIONS = {
    "europe": ("europe", "eu", "emea", "european union", "eea"),
    "north america": ("north america", "americas", "na"),
    "latin america": ("latam", "latin america", "south america", "americas"),
    "asia": ("asia", "apac", "asia pacific"),
}
COUNTRY_REGIONS = {
    **{c: ("europe",) for c in (
        "netherlands", "holland", "amsterdam", "rotterdam", "utrecht", "eindhoven", "the hague", "germany",
        "france", "spain", "portugal", "italy", "ireland", "belgium", "poland", "sweden", "denmark", "norway",
        "finland", "austria", "switzerland", "czech", "romania", "greece", "united kingdom", "uk", "london",
        "berlin", "paris", "dublin", "lisbon", "madrid", "barcelona", "warsaw")},
    **{c: ("north america",) for c in ("usa", "us", "united states", "canada", "toronto", "new york")},
    **{c: ("asia",) for c in ("india", "singapore", "japan", "hyderabad", "bangalore", "bengaluru")},
    **{c: ("latin america",) for c in ("mexico", "brazil", "argentina", "colombia", "chile")},
}


def _has_word(text: str, word: str) -> bool:
    return re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", text) is not None


def matches_location(job: JobResult, location: str, remote_only: bool) -> bool:
    if remote_only and not job.remote:
        return False
    location = (location or "").strip().lower()
    if not location:
        return True
    if location == "remote":
        return job.remote
    loc = job.location.lower()
    for part in (p.strip() for p in location.split(",")):
        if not part:
            continue
        if part in loc:
            return True
        if job.remote:
            if any(_has_word(loc, w) for w in EVERYWHERE):
                return True
            for region in COUNTRY_REGIONS.get(part, ()):
                if any(_has_word(loc, alias) for alias in REGIONS[region]):
                    return True
    return False
