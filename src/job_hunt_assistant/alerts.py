"""Read jobs out of job alert emails and rate how well each fits you.

Alert emails only carry a title, company and location (no full description),
so each job gets a *fit* score from:
- how closely its title matches the roles you want (your settings, plus the
  names of your LinkedIn alerts, which the emails mention), and
- which of your CV's skills appear in the title or the email's text,
with a penalty for senior or manager roles if you choose to skip those.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from html import unescape
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from .matcher import find_skills
from .search import parse_board_link

SENDERS = {
    "jobalerts-noreply@linkedin.com": "linkedin",
    "jobs-noreply@linkedin.com": "linkedin",
    "donotreply@match.indeed.com": "indeed",
    "alert@indeed.com": "indeed",
    "alerts@ziprecruiter.com": "ziprecruiter",
}
GMAIL_QUERY = ("from:(jobalerts-noreply@linkedin.com OR jobs-noreply@linkedin.com OR "
               "match.indeed.com OR alert@indeed.com OR alerts@ziprecruiter.com)")

SENIOR = re.compile(r"\b(senior|sr\.?|staff|principal|lead|manager|director|head of|vp|architect)\b", re.I)
LINKEDIN_NOISE = re.compile(
    r"(school alumni|actively hiring|actively recruiting|apply with|easy apply|connections?\b|"
    r"promoted|be an early applicant|^hi\b|this is based on your alert|is hiring for|"
    r"^see all jobs|^\$[\d,]|salary|/hour|/year|^view job)",
    re.I,
)
ALERT_NAME = re.compile(r"based on your alert for [“\"']([^”\"']+)[”\"']", re.I)
STOP = {"and", "or", "the", "a", "an", "of", "for", "in", "to", "with", "i", "ii", "iii", "-", "&", "/"}


@dataclass
class AlertJob:
    source: str
    title: str
    company: str
    location: str = ""
    url: str = ""
    snippet: str = ""
    alert_name: str | None = None
    fit: int = 0
    reasons: list[str] = field(default_factory=list)
    senior: bool = False

    @property
    def key(self) -> str:
        """Identifies the same job across emails (LinkedIn re-sends jobs a lot)."""
        m = re.search(r"linkedin\.com/(?:comm/)?jobs/view/(\d+)", self.url)
        if m:
            return f"linkedin:{m.group(1)}"
        board = parse_board_link(self.url) if self.url else None
        if board:
            return f"{board[0]}:{urlparse(self.url).path.lower()}"
        return f"{_norm(self.title)}|{_norm(self.company)}"

    def to_dict(self) -> dict:
        data = asdict(self)
        data["key"] = self.key
        return data


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def canonical_url(url: str) -> str:
    """Strip tracking from LinkedIn links; keep other links as sent."""
    m = re.search(r"linkedin\.com/(?:comm/)?jobs/view/(\d+)", url)
    return f"https://www.linkedin.com/jobs/view/{m.group(1)}/" if m else url


def html_to_text_with_links(html: str) -> str:
    """Email HTML -> text, keeping each link as 'text <url>' so parsers can find it."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["style", "script", "head"]):
        tag.decompose()
    for a in soup.find_all("a", href=True):
        label = a.get_text(" ", strip=True)
        a.replace_with(f"{label} <{a['href']}>\n")
    for br in soup.find_all(["br", "p", "div", "tr", "li", "h1", "h2", "h3", "td"]):
        br.insert_after("\n")
    text = unescape(soup.get_text())
    text = re.sub(r"[ \t ‌͏]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


# ----------------------------------------------------------------- parsers ---

def parse_linkedin(text: str) -> list[AlertJob]:
    alert = ALERT_NAME.search(text)
    alert_name = alert.group(1).strip() if alert else None
    jobs: list[AlertJob] = []
    for block in re.split(r"\n-{10,}\n", text):
        m = re.search(r"View job:\s*(https?://\S+)", block) or re.search(
            r"<(https?://[^>\s]*linkedin\.com/(?:comm/)?jobs/view/\d+[^>\s]*)>", block)
        if not m:
            continue
        before = block[: m.start()]
        lines = [l.strip() for l in before.splitlines() if l.strip()]
        lines = [l for l in lines if not LINKEDIN_NOISE.search(l)]
        if len(lines) < 2:
            continue
        title, company = lines[0], lines[1]
        location = lines[2] if len(lines) > 2 else ""
        jobs.append(AlertJob("linkedin", title, company, location, canonical_url(m.group(1)),
                             alert_name=alert_name))
    return jobs


def parse_indeed(text: str, subject: str) -> list[AlertJob]:
    m = re.match(r"\s*(.+?)\s+@\s+(.+?)\s*$", subject or "")
    url = re.search(r"View job:\s*(https?://\S+)", text) or re.search(r"<(https?://[^>\s]*indeed\.com[^>\s]*)>", text)
    if not m or not url:
        return []
    title, company = m.group(1), m.group(2)
    lines = [l.strip() for l in text.splitlines()]
    location = ""
    for i, line in enumerate(lines[:-1]):
        if line == company and lines[i + 1] and not lines[i + 1].lower().startswith(("salary", "job type")):
            location = lines[i + 1]
            break
    intro = text.split("\n\n")[1] if "\n\n" in text else ""
    return [AlertJob("indeed", title, company, location, url.group(1), snippet=intro[:600])]


ZIP_JOB = re.compile(
    r"^[ \t]*(?P<title>[^\n<>]{3,160}?)[ \t]*<(?P<url>https://www\.ziprecruiter\.com/e?km/[^>\s]+)>[ \t]*\n\s*\n"
    r"[ \t]*(?P<company>[^\n•]+?)[ \t]*•[ \t]*(?P<loc>[^\n•]+)",
    re.M,
)
ZIP_NOT_TITLES = {"view details", "1-click apply", "view more jobs", "apply now"}


def parse_ziprecruiter(text: str) -> list[AlertJob]:
    jobs, seen = [], set()
    for m in ZIP_JOB.finditer(text):
        title = m.group("title").strip()
        if title.lower() in ZIP_NOT_TITLES:
            continue
        job = AlertJob("ziprecruiter", title, m.group("company").strip(), m.group("loc").strip(), m.group("url"))
        if job.key not in seen:
            seen.add(job.key)
            jobs.append(job)
    return jobs


def parse_board_links(text: str) -> list[AlertJob]:
    """Any email: links straight to Greenhouse, Lever or Ashby job pages."""
    jobs = []
    for m in re.finditer(r"(?:(?P<label>[^\n<>]{3,120}?)\s*)?<?(?P<url>https://(?:boards|job-boards)\.greenhouse\.io/[^\s>]+"
                         r"|https://jobs\.lever\.co/[^\s>]+|https://jobs\.ashbyhq\.com/[^\s>]+)>?", text):
        board = parse_board_link(m.group("url"))
        if not board or "/jobs/" not in m.group("url") and board[0] == "greenhouse":
            continue
        label = (m.group("label") or "").split(":")[-1].strip(" -") or "Job posting"
        jobs.append(AlertJob(board[0], label, board[1].replace("-", " ").title(), url=m.group("url")))
    return jobs


def parse_email(sender: str, subject: str, text: str) -> list[AlertJob]:
    sender = (sender or "").lower()
    addr = re.search(r"[\w.+-]+@[\w.-]+", sender)
    source = SENDERS.get(addr.group(0) if addr else sender)
    if source == "linkedin":
        jobs = parse_linkedin(text)
    elif source == "indeed":
        jobs = parse_indeed(text, subject)
    elif source == "ziprecruiter":
        jobs = parse_ziprecruiter(text)
    else:
        jobs = []
    return jobs or parse_board_links(text)


# ------------------------------------------------------------------ fit -----

def _tokens(s: str) -> set[str]:
    return {t for t in re.split(r"[^a-z0-9+#]+", s.lower()) if t and t not in STOP}


ALIASES = {"ai": {"artificial", "intelligence"}, "ml": {"machine", "learning"},
           "swe": {"software", "engineer"}, "intern": {"internship", "co-op", "coop"}}


def _expand(tokens: set[str]) -> set[str]:
    out = set(tokens)
    for short, long in ALIASES.items():
        if short in tokens:
            out |= long
        if long <= tokens:
            out.add(short)
    if "internship" in tokens:
        out.add("intern")
    return out


def rate(job: AlertJob, roles: list[str], cv_skills: set[str], skip_senior: bool = True) -> AlertJob:
    title_tokens = _expand(_tokens(job.title))
    best, best_role = 0.0, None
    for role in roles:
        role_tokens = _expand(_tokens(role))
        if not role_tokens:
            continue
        overlap = len(role_tokens & title_tokens) / len(role_tokens)
        if overlap > best:
            best, best_role = overlap, role
    role_points = round(70 * best)

    skills = find_skills(f"{job.title}\n{job.snippet}")
    have = sorted(skills & cv_skills)
    skill_points = min(30, 10 * len(have)) if have else (10 if best >= 0.5 else 0)

    reasons = []
    if best_role and best >= 0.5:
        reasons.append(f"matches the role “{best_role}”")
    if have:
        reasons.append("mentions your skills: " + ", ".join(have))
    job.senior = bool(SENIOR.search(job.title))
    penalty = 30 if (job.senior and skip_senior) else 0
    if penalty:
        reasons.append("senior or lead role")
    job.fit = max(0, min(100, role_points + skill_points - penalty))
    job.reasons = reasons or ["no clear match with your roles or skills"]
    return job
