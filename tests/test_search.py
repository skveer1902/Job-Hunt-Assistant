import pytest

from job_hunt_assistant.errors import FetchError, InvalidInputError
from job_hunt_assistant.search import (
    JobSearch, html_to_text, matches_location, parse_board_link, parse_lever,
)

from .conftest import CV

# Sample responses in each source's real format.
GREENHOUSE = {"jobs": [
    {"title": "Backend Engineer", "company_name": "Acme", "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
     "location": {"name": "Remote, United States"}, "first_published": "2026-12-01T10:00:00Z",
     "content": "&lt;p&gt;Python, FastAPI, PostgreSQL, Docker and AWS.&lt;/p&gt;"},
    {"title": "Account Executive", "company_name": "Acme", "absolute_url": "https://boards.greenhouse.io/acme/jobs/2",
     "location": {"name": "New York, NY"}, "content": "&lt;p&gt;Sell things.&lt;/p&gt;"},
]}
LEVER = [{"text": "Python Developer", "hostedUrl": "https://jobs.lever.co/globex/abc", "createdAt": 1796072328947,
          "categories": {"location": "Austin, TX", "commitment": "Full-time"}, "workplaceType": "onsite",
          "descriptionPlain": "We build data pipelines.", "lists": [{"text": "Requirements", "content": "<li>Python</li><li>Kubernetes</li>"}],
          "additionalPlain": ""}]
ASHBY = {"jobs": [
    {"title": "Python Platform Engineer", "location": "Remote", "isRemote": True, "isListed": True,
     "jobUrl": "https://jobs.ashbyhq.com/initech/1", "publishedAt": "2026-12-10T00:00:00Z",
     "descriptionPlain": "Python, Kubernetes, Terraform, Go."},
    {"title": "Hidden Python role", "isListed": False, "jobUrl": "https://jobs.ashbyhq.com/initech/2"},
]}
REMOTIVE = {"jobs": [
    {"title": f"Python Engineer {i}", "company_name": f"Co{i}", "url": f"https://remotive.com/jobs/{i}",
     "candidate_required_location": "USA", "publication_date": "2026-12-0{}T00:00:00".format(i % 9 + 1),
     "description": "<p>Python</p>" + ("<p>FastAPI PostgreSQL Docker AWS</p>" if i % 2 else "<p>Rust Kafka Scala</p>"),
     "tags": ["python"]} for i in range(45)
]}


def fake_get(calls):
    def get(url, params=None):
        calls.append(url)
        if "greenhouse.io/v1/boards/acme" in url:
            return GREENHOUSE
        if "lever.co/v0/postings/globex" in url:
            return LEVER
        if "ashbyhq.com/posting-api/job-board/initech" in url:
            return ASHBY
        if "remotive.com" in url:
            return REMOTIVE
        raise FetchError("not found")
    return get


WATCH = [{"name": "Acme", "board": "greenhouse", "slug": "acme"},
         {"name": "Globex", "board": "lever", "slug": "globex"},
         {"name": "Initech", "board": "ashby", "slug": "initech"}]


def test_html_to_text_unescapes_greenhouse():
    assert html_to_text("&lt;p&gt;Hello &amp;amp; bye&lt;/p&gt;") == "Hello & bye"


def test_lever_includes_requirement_lists():
    job = parse_lever(LEVER, "Globex")[0]
    assert "Kubernetes" in job.text and job.posted_at.startswith("2026")


@pytest.mark.parametrize("link,expected", [
    ("https://boards.greenhouse.io/acme/jobs/123", ("greenhouse", "acme")),
    ("job-boards.greenhouse.io/acme", ("greenhouse", "acme")),
    ("https://jobs.lever.co/globex/abc-123", ("lever", "globex")),
    ("https://jobs.ashbyhq.com/Initech", ("ashby", "initech")),
    ("https://example.com/careers", None),
])
def test_parse_board_link(link, expected):
    assert parse_board_link(link) == expected


def test_search_filters_scores_and_ranks():
    s = JobSearch(get_json=fake_get([]))
    res = s.search(CV, "python", companies=WATCH, sources=["companies"])
    titles = [j["title"] for j in res["jobs"]]
    assert "Account Executive" not in titles          # doesn't match "python"
    assert "Hidden Python role" not in titles          # unlisted on Ashby
    assert titles[0] == "Backend Engineer"             # best CV match first
    scores = [j["score"] for j in res["jobs"]]
    assert scores == sorted(scores, reverse=True)
    assert "text" not in res["jobs"][0]                # long descriptions stay on the server


def test_pages_of_twenty():
    calls = []
    s = JobSearch(get_json=fake_get(calls))
    first = s.search(CV, "python", sources=["remotive"])
    assert first["total"] == 45 and len(first["jobs"]) == 20 and first["has_more"]
    second = s.page(first["search_id"], 20)
    third = s.page(first["search_id"], 40)
    assert len(second["jobs"]) == 20 and len(third["jobs"]) == 5 and not third["has_more"]
    urls = [j["url"] for j in first["jobs"] + second["jobs"] + third["jobs"]]
    assert len(set(urls)) == 45                        # no repeats across pages
    assert len(calls) == 1                             # paging doesn't re-download
    s.search(CV, "python", sources=["remotive"])
    assert len(calls) == 1                             # repeat search is cached


def test_already_saved_jobs_are_left_out():
    s = JobSearch(get_json=fake_get([]))
    res = s.search(CV, "python", companies=WATCH[:1], sources=["companies"],
                   exclude_urls=["https://boards.greenhouse.io/acme/jobs/1"])
    assert res["total"] == 0


def test_location_and_remote_filters():
    s = JobSearch(get_json=fake_get([]))
    austin = s.search(CV, "python", "Austin", companies=WATCH, sources=["companies"])
    assert [j["company"] for j in austin["jobs"]] == ["Globex"]
    remote = s.search(CV, "python", remote_only=True, companies=WATCH, sources=["companies"])
    assert {j["company"] for j in remote["jobs"]} == {"Acme", "Initech"}


def test_location_does_not_match_inside_words():
    from job_hunt_assistant.search import JobResult
    job = JobResult(source="x", company="c", title="t", url="u", location="Austin, TX")
    assert matches_location(job, "austin", False)
    assert not matches_location(job, "boston", False)


def test_one_broken_source_does_not_break_search():
    s = JobSearch(get_json=fake_get([]))
    watch = WATCH[:1] + [{"name": "Gone", "board": "lever", "slug": "gone"}]
    res = s.search(CV, "python", companies=watch, sources=["companies"])
    assert res["total"] == 1 and res["problems"] and "Gone" in res["problems"][0]


def test_detect_board_by_name_and_link():
    s = JobSearch(get_json=fake_get([]))
    assert s.detect_board("Initech")["board"] == "ashby"
    found = s.detect_board("https://jobs.lever.co/globex/abc")
    assert found["board"] == "lever" and found["open_jobs"] == 1
    with pytest.raises(InvalidInputError, match="doesn't post jobs on Greenhouse"):
        s.detect_board("Nonexistent Corp")


def test_network_problems_are_reported_not_hidden():
    def offline(url, params=None):
        raise ConnectionError("SSL: CERTIFICATE_VERIFY_FAILED")
    s = JobSearch(get_json=offline)
    with pytest.raises(FetchError, match="Couldn't reach the job boards.*CERTIFICATE_VERIFY_FAILED"):
        s.detect_board("Stripe")
    with pytest.raises(FetchError, match="Couldn't reach any job source.*CERTIFICATE_VERIFY_FAILED"):
        s.search(CV, "python", sources=["remotive"])


def test_bad_input():
    s = JobSearch(get_json=fake_get([]))
    with pytest.raises(InvalidInputError):
        s.search(CV, "  ", sources=["remotive"])
    with pytest.raises(InvalidInputError):
        s.fetch_board("greenhouse", "../etc/passwd")
    with pytest.raises(InvalidInputError, match="expired"):
        s.page("nope", 0)


def test_tools_flow(tools):
    tools.search = JobSearch(get_json=fake_get([]))
    company = tools.watch_company("https://boards.greenhouse.io/acme")
    assert company["name"] == "Acme" and company["open_jobs"] == 2
    res = tools.search_jobs("python", sources=["companies"])
    saved = tools.save_search_result(res["search_id"], res["jobs"][0]["url"])
    assert saved["match"]["missing"] == res["jobs"][0]["missing"] and saved["description"]
    again = tools.search_jobs("python", sources=["companies"])
    assert again["total"] == 0          # saved jobs drop out of new searches


@pytest.mark.parametrize("job_loc,remote,where,ok", [
    ("Amsterdam, Netherlands", False, "Netherlands", True),
    ("Europe", True, "Netherlands", True),
    ("EMEA", True, "netherlands", True),
    ("Worldwide", True, "Netherlands", True),
    ("USA", True, "Netherlands", False),
    ("Europe", False, "Netherlands", False),           # on-site in another European city: no
    ("Remote, Americas", True, "US", True),
    ("Austin, TX", False, "Boston", False),
])
def test_region_aware_location(job_loc, remote, where, ok):
    from job_hunt_assistant.search import JobResult
    job = JobResult(source="x", company="c", title="t", url="u", location=job_loc, remote=remote)
    assert matches_location(job, where, False) is ok
