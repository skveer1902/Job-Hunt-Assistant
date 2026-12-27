import pytest
from fastapi.testclient import TestClient

from job_hunt_assistant.web import create_app


@pytest.fixture
def client(tools):
    app = create_app(tools, has_api_key=True, allowed_hosts={"testserver"})
    return TestClient(app)


def test_page_loads(client):
    res = client.get("/")
    assert res.status_code == 200 and "Job hunt" in res.text


def test_rejects_non_local_hosts(tools):
    client = TestClient(create_app(tools, has_api_key=True))  # default: local hosts only
    res = client.get("/api/applications", headers={"host": "evil.example.com"})
    assert res.status_code == 403
    ok = client.get("/api/applications", headers={"host": "127.0.0.1:8765"})
    assert ok.status_code == 200


def test_status(client):
    assert client.get("/api/status").json()["has_cv"] is True


def test_analyze_save_move_and_delete(client):
    analysis = client.post("/api/analyze", json={"url": "https://acme.com/jobs/1"}).json()
    assert analysis["job"]["company"] == "Acme"
    assert "kubernetes" in analysis["match"]["missing"]

    job, match = analysis["job"], analysis["match"]
    saved = client.post("/api/applications", json={
        "company": job["company"], "title": job["title"], "url": job["url"],
        "match_score": match["score"], "location": job["location"],
        "description": job["text"], "match": match,
    }).json()
    assert saved["match"]["missing"] == match["missing"]  # stored for the cards

    moved = client.patch(f"/api/applications/{saved['id']}", json={"status": "applied", "notes": "Sent"}).json()
    assert moved["status"] == "applied" and moved["notes"] == "Sent"

    board = client.get("/api/applications").json()
    assert board["counts"]["applied"] == 1

    assert client.delete(f"/api/applications/{saved['id']}").status_code == 200
    assert client.get(f"/api/applications/{saved['id']}").status_code == 404


def test_analyze_pasted_text(client):
    res = client.post("/api/analyze", json={"company": "Globex", "title": "Eng", "text": "Python and Rust"})
    data = res.json()
    assert data["job"]["company"] == "Globex"
    assert data["match"]["missing"] == ["rust"]


def test_errors_are_readable(client):
    assert client.post("/api/analyze", json={"text": "  "}).json()["error"].startswith("Paste the job")
    bad = client.post("/api/applications", json={"company": "A", "title": "B", "status": "ghosted"})
    assert bad.status_code == 400 and "Unknown status" in bad.json()["error"]
    assert client.patch("/api/applications/999", json={"status": "applied"}).status_code == 404


def test_letter_flow(client, tools):
    app = client.post("/api/applications", json={
        "company": "Acme", "title": "Engineer", "description": "Python role"}).json()
    draft = client.post(f"/api/applications/{app['id']}/letters", json={}).json()
    assert draft["status"] == "pending"
    detail = client.get(f"/api/applications/{app['id']}").json()
    assert detail["letters"][0]["status"] == "pending"

    approved = client.post(f"/api/letters/{draft['draft_id']}/approve", json={"edited_body": "Edited."}).json()
    assert approved["status"] == "approved"
    assert open(approved["file_path"], encoding="utf-8").read().strip().endswith("Edited.")


def test_letter_needs_description(client):
    app = client.post("/api/applications", json={"company": "Acme", "title": "Engineer"}).json()
    res = client.post(f"/api/applications/{app['id']}/letters", json={})
    assert res.status_code == 400 and "no saved description" in res.json()["error"]


def test_old_databases_get_new_columns(tmp_path):
    import sqlite3

    from job_hunt_assistant.db import ApplicationStore

    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:  # the first release's table
        conn.execute("""CREATE TABLE applications (id INTEGER PRIMARY KEY AUTOINCREMENT,
            company TEXT NOT NULL, title TEXT NOT NULL, url TEXT UNIQUE,
            status TEXT NOT NULL DEFAULT 'saved', match_score INTEGER, notes TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
        conn.execute("INSERT INTO applications (company, title, created_at, updated_at) VALUES ('Old', 'Job', 'x', 'x')")
    store = ApplicationStore(path)
    assert store.list_applications()[0]["company"] == "Old"
    assert store.save_application("New", "Job", location="Remote")["location"] == "Remote"


def test_search_endpoints(client, tools):
    from job_hunt_assistant.search import JobSearch

    from .test_search import fake_get

    tools.search = JobSearch(get_json=fake_get([]))
    added = client.post("/api/companies", json={"name_or_link": "acme"}).json()
    assert added["board"] == "greenhouse"
    assert len(client.get("/api/companies").json()) == 1

    first = client.post("/api/search", json={"query": "python", "sources": ["companies", "remotive"]}).json()
    assert len(first["jobs"]) == 20 and first["has_more"]
    more = client.get(f"/api/search/{first['search_id']}", params={"offset": 20}).json()
    assert more["offset"] == 20 and more["jobs"]

    saved = client.post("/api/search/save", json={"search_id": first["search_id"], "url": first["jobs"][0]["url"]}).json()
    assert saved["created"] is True
    assert client.delete(f"/api/companies/{added['id']}").status_code == 200


def test_email_endpoints(client, tools):
    from job_hunt_assistant.gmail import AlertEmail

    from .test_alerts import LINKEDIN, FakeGmail

    tools.gmail = FakeGmail([AlertEmail("m1", "jobalerts-noreply@linkedin.com", "s", None, LINKEDIN)])
    assert client.get("/api/email/settings").json()["connected"] is True
    assert client.post("/api/email/check").json()["new_jobs"] == 3
    jobs = client.get("/api/email/jobs").json()
    assert jobs["jobs"] and jobs["jobs"][0]["fit"] >= 40
    saved = client.put("/api/email/settings", json={"roles": ["AI Engineer"], "skip_senior": False}).json()
    assert saved["roles"] == ["AI Engineer"] and saved["skip_senior"] is False
    first = client.get("/api/email/jobs").json()["jobs"][0]
    app = client.post(f"/api/email/jobs/{first['id']}/add").json()
    assert app["title"] == first["title"]
    assert client.post("/api/email/jobs/9999/dismiss").status_code == 404


def test_stats_endpoint(client, tools):
    tools.save_application("Acme", "Engineer", status="applied")
    st = client.get("/api/stats", params={"tz_offset": -300}).json()
    assert st["applied_today"] == 1 and len(st["series"]["applied"]) == 30
    assert client.put("/api/tracking/settings", json={"goal": 12}).json()["goal"] == 12


def test_ai_endpoints(client, tools):
    from dataclasses import replace
    from pathlib import Path

    from job_hunt_assistant.config import Settings
    from job_hunt_assistant.providers import AIChoice

    base = Settings(api_key=None, model="c", db_path=Path("x"), cv_path=Path("x"), letters_dir=Path("x"), log_level="INFO")
    tools.ai = AIChoice(tools.store, replace(base, gemini_api_key="g"))
    assert client.get("/api/ai").json()["current"] == "gemini"
    st = client.get("/api/status").json()
    assert st["ai"]["current"] == "gemini" and st["has_api_key"] is True
    assert client.put("/api/ai", json={"provider": "claude"}).json()["current"] == "claude"
    assert client.get("/api/status").json()["has_api_key"] is False      # Claude has no key here
    assert client.put("/api/ai", json={"provider": "gpt"}).status_code == 400


def test_email_jobs_rejects_unknown_priority(client):
    assert client.get("/api/email/jobs?priority=urgent").status_code == 400
    assert client.get("/api/email/jobs?priority=high&place=Remote&day=today&tz_offset=-300").status_code == 200
