"""Job alert parsing, using the layouts of real alert emails (names and links changed)."""

import base64

import pytest

from job_hunt_assistant.alerts import AlertJob, canonical_url, html_to_text_with_links, parse_email, rate
from job_hunt_assistant.gmail import AlertEmail, body_text

LINKEDIN = """Hi Alex,
Powerus is hiring for a Machine Learning Engineer role. This is based on your alert for “Machine Learning Engineer”.
Machine Learning Engineer
Powerus
Rock Hill, SC

3 school alumni
Apply with resume & profile
View job: https://www.linkedin.com/comm/jobs/view/4501040270/?trackingId=abc%3D%3D&refId=x&trk=eml-email_job_alert

---------------------------------------------------------

AI/ML Engineer
University of South Carolina
Columbia, SC

This company is actively hiring
View job: https://www.linkedin.com/comm/jobs/view/4500056816/?trackingId=def

---------------------------------------------------------

Senior Machine Learning Engineer
Northwestern Memorial Hospital
Chicago, IL

2 school alumni
View job: https://www.linkedin.com/comm/jobs/view/4499715277/?trackingId=ghi

---------------------------------------------------------

See all jobs on LinkedIn: https://www.linkedin.com/comm/jobs/search-results/?keywords=Machine+Learning+Engineer
Manage your job alerts: https://www.linkedin.com/comm/jobs/alerts?lipi=x
"""

INDEED = """Hi Alex,

Your AI/ML engineering experience could be a strong match for this AI Engineer role at Applied Intuition. If you're interested in leveraging your skills in generative AI, Python and model evaluation, you can apply now.

AI Engineer
Applied Intuition
Remote
Salary: $96,600 - $117,000 a year
Job type: Contract

Benefits:
  - Dental insurance

View job: https://cts.indeed.com/v3/H4sIAAAA/abc
Apply now: https://cts.indeed.com/v3/H4sIAAAA/abc
"""

ZIP = """ <https://www.ziprecruiter.com/km/AAEYFz?tsid=1>

Hi Alex,
 Here are today's jobs recommended for you:
 Data Software Engineer (part-time work from home) - AI Trainer <https://www.ziprecruiter.com/ekm/AAGqCk?tsid=1&auth_token=x>

DataAnnotation • Bloomfield Hills, MI • On-site +1

$40 - $125/hr

 View Details <https://www.ziprecruiter.com/ekm/AAGqCk?tsid=1&auth_token=x>
 Junior Python Developer <https://www.ziprecruiter.com/ekm/AAHtZj?tsid=1>

Leidos • Columbia, MD • On-site

$71K - $129K/yr

 View Details <https://www.ziprecruiter.com/ekm/AAHtZj?tsid=1>
 Geoscience and Petrotechnical Internship <https://www.ziprecruiter.com/ekm/AAEez0?tsid=1>

Schlumberger • Geneseo, NY • On-site

 View Details <https://www.ziprecruiter.com/ekm/AAEez0?tsid=1>

 View More Jobs <https://www.ziprecruiter.com/km/AAFZn0?tsid=1>
"""


def test_linkedin_digest():
    jobs = parse_email("LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>", "Powerus ML Engineer and 39 other jobs", LINKEDIN)
    assert [(j.title, j.company, j.location) for j in jobs] == [
        ("Machine Learning Engineer", "Powerus", "Rock Hill, SC"),
        ("AI/ML Engineer", "University of South Carolina", "Columbia, SC"),
        ("Senior Machine Learning Engineer", "Northwestern Memorial Hospital", "Chicago, IL"),
    ]
    assert jobs[0].url == "https://www.linkedin.com/jobs/view/4501040270/"   # tracking removed
    assert jobs[0].key == "linkedin:4501040270"
    assert jobs[0].alert_name == "Machine Learning Engineer"


def test_indeed_single_job():
    [job] = parse_email("Indeed <donotreply@match.indeed.com>", "AI Engineer @ Applied Intuition", INDEED)
    assert (job.title, job.company, job.location) == ("AI Engineer", "Applied Intuition", "Remote")
    assert job.url.startswith("https://cts.indeed.com/") and "Python" in job.snippet


def test_ziprecruiter_list():
    jobs = parse_email("ZipRecruiter <alerts@ziprecruiter.com>", "jobs for you", ZIP)
    assert [(j.title, j.company, j.location) for j in jobs] == [
        ("Data Software Engineer (part-time work from home) - AI Trainer", "DataAnnotation", "Bloomfield Hills, MI"),
        ("Junior Python Developer", "Leidos", "Columbia, MD"),
        ("Geoscience and Petrotechnical Internship", "Schlumberger", "Geneseo, NY"),
    ]


def test_unknown_sender_finds_board_links():
    text = "Check this out: Backend Engineer <https://boards.greenhouse.io/acme/jobs/123>"
    [job] = parse_email("friend@example.com", "fwd", text)
    assert job.source == "greenhouse" and job.title == "Backend Engineer" and job.company == "Acme"


def test_canonical_url_leaves_other_links():
    assert canonical_url("https://x.com/a?b=1") == "https://x.com/a?b=1"


def test_html_fallback_keeps_links():
    html = '<table><tr><td><a href="https://www.linkedin.com/comm/jobs/view/42/?t=1">ML Engineer</a></td></tr></table>'
    assert "ML Engineer <https://www.linkedin.com/comm/jobs/view/42/?t=1>" in html_to_text_with_links(html)


def test_body_text_prefers_plain_and_falls_back_to_html():
    enc = lambda s: base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")
    plain = {"mimeType": "multipart/alternative", "parts": [
        {"mimeType": "text/plain", "body": {"data": enc("View job: https://x.com/1")}},
        {"mimeType": "text/html", "body": {"data": enc("<p>ignored</p>")}}]}
    assert body_text(plain) == "View job: https://x.com/1"
    no_links = {"mimeType": "multipart/alternative", "parts": [
        {"mimeType": "text/plain", "body": {"data": enc("Open in a browser")}},
        {"mimeType": "text/html", "body": {"data": enc('<a href="https://x.com/2">Job</a>')}}]}
    assert "Job <https://x.com/2>" in body_text(no_links)


# ------------------------------------------------------------------ fit -----

ROLES = ["Machine Learning Engineer", "AI Engineer", "Software Engineer Intern"]
SKILLS = {"python", "machine learning", "llm", "aws"}


@pytest.mark.parametrize("title,low,high", [
    ("Machine Learning Engineer", 80, 100),
    ("AI/ML Engineer", 70, 100),                       # aliases: AI, ML
    ("Artificial Intelligence Engineer I", 70, 100),
    ("Software Engineering Intern - Summer 2027", 40, 80),
    ("Geoscience and Petrotechnical Internship", 0, 30),
    ("Account Executive", 0, 10),
])
def test_fit_by_title(title, low, high):
    job = rate(AlertJob("x", title, "Co"), ROLES, SKILLS)
    assert low <= job.fit <= high, (title, job.fit, job.reasons)


def test_senior_roles_can_be_skipped():
    a = rate(AlertJob("x", "Senior Machine Learning Engineer", "Co"), ROLES, SKILLS, skip_senior=True)
    b = rate(AlertJob("x", "Senior Machine Learning Engineer", "Co"), ROLES, SKILLS, skip_senior=False)
    assert a.senior and a.fit == b.fit - 30 and "senior or lead role" in a.reasons


def test_skills_in_email_text_raise_fit():
    plain = rate(AlertJob("x", "AI Engineer", "Co"), ROLES, SKILLS)
    rich = rate(AlertJob("x", "AI Engineer", "Co", snippet="Python, LLMs and AWS"), ROLES, SKILLS)
    assert rich.fit > plain.fit and any("python" in r for r in rich.reasons)


# ------------------------------------------------------------ whole flow ----

class FakeGmail:
    def __init__(self, emails):
        self.emails, self.connected, self.has_credentials_file = emails, True, True

    def alert_emails(self, days=7, skip_ids=frozenset(), max_messages=200):
        return [e for e in self.emails if e.id not in skip_ids]

    def application_emails(self, days=30, skip_ids=frozenset(), max_messages=300):
        return [e for e in getattr(self, "app_emails", []) if e.id not in skip_ids]


def test_check_email_rates_dedupes_and_pages(tools):
    tools.gmail = FakeGmail([
        AlertEmail("m1", "jobalerts-noreply@linkedin.com", "s", "2026-12-11T20:00:00+00:00", LINKEDIN),
        AlertEmail("m2", "donotreply@match.indeed.com", "AI Engineer @ Applied Intuition", "2026-12-12T06:00:00+00:00", INDEED),
        AlertEmail("m3", "alerts@ziprecruiter.com", "jobs", "2026-12-12T17:00:00+00:00", ZIP),
        AlertEmail("m4", "jobalerts-noreply@linkedin.com", "again", "2026-12-13T20:00:00+00:00", LINKEDIN),
    ])
    result = tools.check_email()
    assert result["emails_read"] == 4 and result["jobs_found"] == 10
    assert result["new_jobs"] == 7   # LinkedIn repeats merged

    # No roles set yet: the LinkedIn alert name stands in for them.
    cfg = tools.email_settings()
    assert cfg["roles"] == [] and cfg["suggested_roles"] == ["Machine Learning Engineer"]
    shown = tools.email_jobs()
    assert {j["title"] for j in shown["jobs"][:2]} == {"Machine Learning Engineer", "AI/ML Engineer"}
    assert all(j["fit"] >= 40 for j in shown["jobs"]) and shown["hidden"] > 0
    assert tools.email_jobs(show_all=True)["total"] == 7

    # Running again reads nothing new.
    assert tools.check_email()["emails_read"] == 0

    # Choosing roles re-rates what's stored.
    tools.save_email_settings(roles=["Python Developer"], min_fit=40)
    titles = [j["title"] for j in tools.email_jobs()["jobs"]]
    assert titles[0] == "Junior Python Developer"

    # Add one to the board; it leaves the email list.
    job_id = tools.email_jobs()["jobs"][0]["id"]
    app = tools.add_email_job(job_id)
    assert app["company"] == "Leidos" and app["match"]["method"] == "email"
    assert job_id not in [j["id"] for j in tools.email_jobs(show_all=True)["jobs"]]
    tools.dismiss_email_job(tools.email_jobs(show_all=True)["jobs"][0]["id"])
    assert tools.email_jobs(show_all=True)["total"] == 5


def test_not_connected_message(tools, tmp_path):
    from job_hunt_assistant.errors import ConfigError
    from job_hunt_assistant.gmail import GmailReader

    tools.gmail = GmailReader(tmp_path / "creds.json", tmp_path / "token.json")
    with pytest.raises(ConfigError, match="isn't connected"):
        tools.check_email()
    with pytest.raises(ConfigError, match="isn't set up yet"):
        tools.gmail.connect()


# ---------- filters on the From email page ----------
from datetime import datetime, timedelta, timezone as _tz

from job_hunt_assistant.tools import place_of


def _seed(store, rows):
    for i, (fit, loc, when) in enumerate(rows):
        store.upsert_email_job({"key": f"k{i}", "source": "linkedin", "title": f"Engineer {i}", "company": f"Co {i}",
                                "location": loc, "fit": fit, "reasons": []}, when)


def test_place_groups_locations():
    assert place_of("Amsterdam, North Holland, Netherlands") == "Netherlands"
    assert place_of("Charlotte, NC") == "NC, US"
    assert place_of("Raleigh, NC, United States") == "NC, US"
    assert place_of("United States (Remote)") == "United States"
    assert place_of("Remote - US") == "Remote"
    assert place_of("") == "Not listed"
    assert place_of("Los Altos, CA 94022") == "CA, US"


def test_email_filters(tools):
    now = datetime.now(_tz.utc)
    _seed(tools.store, [
        (85, "Amsterdam, Netherlands", now.isoformat()),
        (60, "Charlotte, NC", now.isoformat()),
        (45, "Remote", (now - timedelta(days=1)).isoformat()),
        (90, "Rotterdam, Netherlands", (now - timedelta(days=3)).isoformat()),
    ])
    def titles(**kw):
        return sorted(j["location"] for j in tools.email_jobs(**kw)["jobs"])

    assert titles(priority="high") == ["Amsterdam, Netherlands", "Rotterdam, Netherlands"]
    assert titles(priority="low") == ["Remote"]                  # low shows even below the min-fit cut-off
    assert titles(place="Netherlands", day="today") == ["Amsterdam, Netherlands"]
    assert titles(day="yesterday") == ["Remote"]
    assert titles(day="yesterday", priority="low") == ["Remote"]
    assert len(titles(day="week")) == 4
    facets = tools.email_jobs()["facets"]
    assert {"value": "Netherlands", "count": 2} in facets["places"]
    assert facets["places"][0]["value"] == "Remote"
    assert facets["priorities"] == {"high": 2, "medium": 1, "low": 1}
