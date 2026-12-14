from pathlib import Path
from types import SimpleNamespace

import pytest

from job_hunt_assistant.cover_letter import CoverLetterWriter
from job_hunt_assistant.db import ApplicationStore
from job_hunt_assistant.fetcher import JobPosting
from job_hunt_assistant.tools import JobHuntTools

CV = """Python developer. Built REST APIs with FastAPI and PostgreSQL.
Deployed services with Docker on AWS. Git, Linux, pytest."""

JOB = """Backend Engineer. Requirements: 3+ years of Python, FastAPI or Django,
PostgreSQL, Docker, Kubernetes and AWS. Nice to have: Kafka."""


class FakeMessages:
    def __init__(self, text="Dear Hiring Manager,\n\nI'd love to join."):
        self.text = text
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=self.text)])


class FakeClient:
    def __init__(self, text=None):
        self.messages = FakeMessages(text) if text is not None else FakeMessages()


@pytest.fixture
def store(tmp_path: Path) -> ApplicationStore:
    return ApplicationStore(tmp_path / "test.db")


@pytest.fixture
def cv_file(tmp_path: Path) -> Path:
    path = tmp_path / "cv.md"
    path.write_text(CV, encoding="utf-8")
    return path


@pytest.fixture
def fake_client() -> FakeClient:
    return FakeClient()


@pytest.fixture
def tools(store, cv_file, tmp_path, fake_client) -> JobHuntTools:
    def fake_fetch(url: str) -> JobPosting:
        return JobPosting(url=url, title="Backend Engineer", company="Acme",
                          location="Remote", text=JOB, truncated=False)

    return JobHuntTools(
        store=store,
        cv_path=cv_file,
        letters_dir=tmp_path / "letters",
        writer=CoverLetterWriter(client=fake_client),
        fetcher=fake_fetch,
    )
