import json

import httpx
import pytest

from job_hunt_assistant.errors import FetchError, InvalidInputError
from job_hunt_assistant.fetcher import fetch_posting, parse_posting, validate_url


@pytest.mark.parametrize(
    "url",
    ["", "ftp://example.com/job", "file:///etc/passwd", "http://localhost:8000/",
     "http://127.0.0.1/", "http://10.0.0.5/jobs", "http://169.254.169.254/latest/meta-data",
     "http://printer.local/", "https://"],
)
def test_unsafe_or_invalid_urls_are_rejected(url):
    with pytest.raises(InvalidInputError):
        validate_url(url)


def test_public_url_is_accepted():
    assert validate_url("  https://jobs.example.com/123 ") == "https://jobs.example.com/123"


def test_parse_prefers_jsonld():
    data = {
        "@context": "https://schema.org",
        "@type": "JobPosting",
        "title": "ML Engineer",
        "hiringOrganization": {"@type": "Organization", "name": "Globex"},
        "jobLocation": {"address": {"addressLocality": "Austin", "addressRegion": "TX"}},
        "description": "<p>Build <b>PyTorch</b> models.</p><ul><li>Python</li></ul>",
    }
    html = f"""<html><head><title>Careers</title>
    <script type="application/ld+json">{json.dumps(data)}</script></head>
    <body><nav>Menu</nav><p>Unrelated page text</p></body></html>"""
    job = parse_posting(html, "https://globex.com/jobs/1")
    assert job.title == "ML Engineer"
    assert job.company == "Globex"
    assert job.location == "Austin, TX"
    assert "PyTorch" in job.text and "Unrelated" not in job.text


def test_parse_falls_back_to_page_text():
    html = """<html><head><meta property="og:site_name" content="Initech"></head>
    <body><nav>Home | About</nav><main><h1>Data Analyst</h1>
    <p>We need SQL and Python.</p></main><script>var x = 1;</script>
    <footer>Copyright</footer></body></html>"""
    job = parse_posting(html, "https://initech.com/jobs/7")
    assert job.title == "Data Analyst"
    assert job.company == "Initech"
    assert "SQL and Python" in job.text
    assert "var x" not in job.text and "Copyright" not in job.text and "Home" not in job.text


def test_parse_empty_page_raises():
    with pytest.raises(FetchError):
        parse_posting("<html><body><script>app()</script></body></html>", "https://x.com")


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


def test_fetch_success():
    def handler(request):
        return httpx.Response(200, html="<html><body><h1>Engineer</h1><p>Python</p></body></html>")

    job = fetch_posting("https://jobs.example.com/1", client=_client(handler))
    assert job.title == "Engineer"


def test_fetch_http_error():
    with pytest.raises(FetchError, match="404"):
        fetch_posting("https://jobs.example.com/gone", client=_client(lambda r: httpx.Response(404)))


def test_fetch_rejects_non_html():
    handler = lambda r: httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})
    with pytest.raises(FetchError, match="web page"):
        fetch_posting("https://jobs.example.com/a.pdf", client=_client(handler))


def test_fetch_blocks_redirect_to_internal_address():
    def handler(request):
        if request.url.host == "jobs.example.com":
            return httpx.Response(302, headers={"location": "http://127.0.0.1/admin"})
        return httpx.Response(200, html="<p>secret</p>")

    with pytest.raises(InvalidInputError):
        fetch_posting("https://jobs.example.com/r", client=_client(handler))


def test_fetch_timeout():
    def handler(request):
        raise httpx.ConnectTimeout("slow")

    with pytest.raises(FetchError, match="too long"):
        fetch_posting("https://jobs.example.com/slow", client=_client(handler))
