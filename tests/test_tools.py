import asyncio

import pytest

from job_hunt_assistant.cover_letter import CoverLetterWriter, slugify
from job_hunt_assistant.errors import ConfigError, InvalidInputError, JobHuntError
from job_hunt_assistant.server import build_server

from .conftest import FakeClient


def test_full_flow(tools, fake_client):
    job = tools.fetch_job_posting("https://acme.com/jobs/1")
    match = tools.score_cv_match(job["text"])
    app = tools.save_application(job["company"], job["title"], url=job["url"], match_score=match["score"])
    assert app["match_score"] == match["score"]

    draft = tools.draft_cover_letter(job["company"], job["title"], job["text"], application_id=app["id"])
    assert draft["status"] == "pending"
    # The CV and job reach the model, with the anti-fabrication system prompt.
    call = fake_client.messages.calls[0]
    assert "FastAPI" in call["messages"][0]["content"]
    assert "Never invent" in call["system"]

    # Nothing is written to disk before approval.
    assert not tools.letters_dir.exists()
    saved = tools.approve_cover_letter(draft["draft_id"], edited_body="My edited letter.")
    content = open(saved["file_path"], encoding="utf-8").read()
    assert "My edited letter." in content
    assert saved["file_path"].endswith("001-acme-backend-engineer.md")

    with pytest.raises(InvalidInputError):
        tools.approve_cover_letter(draft["draft_id"])


def test_reject_draft(tools):
    draft = tools.draft_cover_letter("Acme", "Engineer", "Python job")
    assert tools.reject_cover_letter(draft["draft_id"])["status"] == "rejected"


def test_missing_cv_gives_helpful_error(tools, tmp_path):
    tools.cv_path = tmp_path / "nope.md"
    with pytest.raises(ConfigError, match="No CV found"):
        tools.score_cv_match("Python")
    # An explicit CV still works.
    assert tools.score_cv_match("Python", cv_text="Python")["score"] == 100


def test_no_api_key():
    with pytest.raises(ConfigError, match="ANTHROPIC_API_KEY"):
        CoverLetterWriter(api_key=None).draft("cv", "Acme", "Eng", "job")


def test_api_failure_is_wrapped():
    class Broken:
        class messages:
            @staticmethod
            def create(**kwargs):
                raise RuntimeError("rate limited")

    with pytest.raises(JobHuntError, match="rate limited"):
        CoverLetterWriter(client=Broken()).draft("cv", "Acme", "Eng", "job")


def test_empty_model_reply():
    with pytest.raises(JobHuntError, match="empty"):
        CoverLetterWriter(client=FakeClient(text="  ")).draft("cv", "Acme", "Eng", "job")


def test_slugify():
    assert slugify("Acme, Inc. (UK)") == "acme-inc-uk"
    assert slugify("!!!") == "letter"


def test_list_applications_has_counts(tools):
    tools.save_application("A", "One", status="applied")
    data = tools.list_applications()
    assert data["counts"]["applied"] == 1 and len(data["applications"]) == 1


def test_mcp_server_registers_all_tools(tools):
    server = build_server(tools)
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert names == {
        "fetch_job_posting", "score_cv_match", "save_application", "update_application_status",
        "list_applications", "draft_cover_letter", "approve_cover_letter", "reject_cover_letter",
        "search_jobs", "more_jobs", "save_search_result", "watch_company",
        "check_email_alerts", "list_email_jobs", "add_email_job",
    }
