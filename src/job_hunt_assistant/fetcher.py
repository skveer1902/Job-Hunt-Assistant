"""Download a job posting and turn it into clean text.

Includes basic SSRF protection: only public http(s) URLs are fetched, so a
malicious prompt can't make the tool read internal services.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import re
from dataclasses import asdict, dataclass
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from .errors import FetchError, InvalidInputError

log = logging.getLogger(__name__)

MAX_BYTES = 2_000_000
MAX_TEXT_CHARS = 20_000
TIMEOUT_SECONDS = 15.0
USER_AGENT = "JobHuntAssistant/0.1 (+https://github.com/)"

_BLOCKED_HOSTS = {"localhost", "localhost.localdomain", "metadata.google.internal"}


@dataclass
class JobPosting:
    url: str
    title: str | None
    company: str | None
    location: str | None
    text: str
    truncated: bool

    def to_dict(self) -> dict:
        return asdict(self)


def validate_url(url: str) -> str:
    """Reject anything that isn't a public http(s) URL."""
    if not url or not url.strip():
        raise InvalidInputError("A URL is required.")
    url = url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise InvalidInputError("Only http and https URLs are supported.")
    host = (parsed.hostname or "").lower()
    if not host:
        raise InvalidInputError("The URL has no host name.")
    if host in _BLOCKED_HOSTS or host.endswith(".local") or host.endswith(".internal"):
        raise InvalidInputError("Local and internal addresses are not allowed.")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return url  # a normal host name
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
        raise InvalidInputError("Private and loopback IP addresses are not allowed.")
    return url


def _clean_whitespace(text: str) -> str:
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def _find_job_jsonld(soup: BeautifulSoup) -> dict | None:
    """Many job boards embed schema.org JobPosting data. Prefer it when present."""
    for tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(tag.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        candidates = data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []
        for item in candidates:
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                return item
    return None


def _jsonld_location(job: dict) -> str | None:
    loc = job.get("jobLocation")
    if isinstance(loc, list):
        loc = loc[0] if loc else None
    if isinstance(loc, dict):
        addr = loc.get("address") or {}
        if isinstance(addr, dict):
            parts = [addr.get("addressLocality"), addr.get("addressRegion"), addr.get("addressCountry")]
            parts = [p if isinstance(p, str) else (p or {}).get("name") for p in parts]
            joined = ", ".join(p for p in parts if p)
            if joined:
                return joined
    if job.get("jobLocationType") == "TELECOMMUTE":
        return "Remote"
    return None


def parse_posting(html: str, url: str) -> JobPosting:
    soup = BeautifulSoup(html, "html.parser")
    job = _find_job_jsonld(soup)

    title = company = location = None
    text = ""
    if job:
        title = job.get("title")
        org = job.get("hiringOrganization")
        company = org.get("name") if isinstance(org, dict) else org
        location = _jsonld_location(job)
        if job.get("description"):
            text = BeautifulSoup(job["description"], "html.parser").get_text("\n")

    if not title:
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"]
        elif soup.find("h1"):
            title = soup.find("h1").get_text(" ", strip=True)
        elif soup.title and soup.title.string:
            title = soup.title.string
    if not company:
        site = soup.find("meta", property="og:site_name")
        if site and site.get("content"):
            company = site["content"]

    if not text:
        for tag in soup(["script", "style", "noscript", "nav", "header", "footer", "svg", "form"]):
            tag.decompose()
        main = soup.find("main") or soup.find("article") or soup.body or soup
        text = main.get_text("\n")

    text = _clean_whitespace(text)
    if not text:
        raise FetchError("The page has no readable text. It may need JavaScript to load.")

    truncated = len(text) > MAX_TEXT_CHARS
    return JobPosting(
        url=url,
        title=title.strip() if isinstance(title, str) else None,
        company=company.strip() if isinstance(company, str) else None,
        location=location,
        text=text[:MAX_TEXT_CHARS],
        truncated=truncated,
    )


def fetch_posting(url: str, client: httpx.Client | None = None) -> JobPosting:
    url = validate_url(url)
    owns_client = client is None
    client = client or httpx.Client(
        timeout=TIMEOUT_SECONDS, follow_redirects=True, headers={"User-Agent": USER_AGENT}
    )
    try:
        log.info("Fetching %s", url)
        resp = client.get(url)
        # Redirects could point somewhere internal, so check the final URL too.
        validate_url(str(resp.url))
        if resp.status_code >= 400:
            raise FetchError(f"The site answered with HTTP {resp.status_code}.")
        ctype = resp.headers.get("content-type", "")
        if "html" not in ctype and "text" not in ctype:
            raise FetchError(f"Expected a web page but got '{ctype or 'unknown'}'.")
        if len(resp.content) > MAX_BYTES:
            raise FetchError("The page is too large to process.")
        return parse_posting(resp.text, str(resp.url))
    except httpx.TimeoutException:
        raise FetchError("The site took too long to respond.")
    except httpx.HTTPError as exc:
        raise FetchError(f"Could not reach the site: {exc.__class__.__name__}.")
    finally:
        if owns_client:
            client.close()


def can_embed(headers) -> bool:
    """Whether a page allows being shown inside another site's frame (our split view)."""
    if (headers.get("x-frame-options") or "").strip():
        return False  # DENY or SAMEORIGIN; both block us
    csp = (headers.get("content-security-policy") or "").lower()
    for directive in csp.split(";"):
        parts = directive.split()
        if parts and parts[0] == "frame-ancestors":
            return "*" in parts[1:]
    return True


def embed_check(url: str, client: httpx.Client | None = None) -> dict:
    """Ask the job page (headers only) whether it can be shown in the split view."""
    url = validate_url(url)
    owns = client is None
    client = client or httpx.Client(timeout=8.0, follow_redirects=True, headers={"User-Agent": USER_AGENT})
    try:
        with client.stream("GET", url) as resp:
            final = validate_url(str(resp.url))
            return {"url": final, "embeddable": resp.status_code < 400 and can_embed(resp.headers)}
    except (httpx.HTTPError, InvalidInputError):
        return {"url": url, "embeddable": False}
    finally:
        if owns:
            client.close()
