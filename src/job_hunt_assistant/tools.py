"""The tool logic, independent of MCP so it is easy to test and reuse."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable

from .config import Settings
from .cover_letter import CoverLetterWriter, write_letter_file
from .db import ApplicationStore
from .errors import ConfigError, InvalidInputError
from .fetcher import JobPosting, fetch_posting
from .matcher import score_match
from .search import JobSearch

log = logging.getLogger(__name__)


class JobHuntTools:
    def __init__(
        self,
        store: ApplicationStore,
        cv_path: Path,
        letters_dir: Path,
        writer: CoverLetterWriter,
        fetcher: Callable[[str], JobPosting] = fetch_posting,
        search: JobSearch | None = None,
    ):
        self.store = store
        self.cv_path = Path(cv_path)
        self.letters_dir = Path(letters_dir)
        self.writer = writer
        self.fetcher = fetcher
        self.search = search or JobSearch()

    @classmethod
    def from_settings(cls, settings: Settings) -> "JobHuntTools":
        return cls(
            store=ApplicationStore(settings.db_path),
            cv_path=settings.cv_path,
            letters_dir=settings.letters_dir,
            writer=CoverLetterWriter(model=settings.model, api_key=settings.api_key),
            search=JobSearch(adzuna_id=settings.adzuna_id, adzuna_key=settings.adzuna_key,
                             adzuna_country=settings.adzuna_country),
        )

    def _cv(self, cv_text: str | None = None) -> str:
        if cv_text and cv_text.strip():
            return cv_text
        if not self.cv_path.exists():
            raise ConfigError(
                f"No CV found at '{self.cv_path}'. Save your CV there as plain text or "
                "Markdown (see data/cv.example.md), or pass cv_text."
            )
        text = self.cv_path.read_text(encoding="utf-8").strip()
        if not text:
            raise ConfigError(f"The CV file '{self.cv_path}' is empty.")
        return text

    # --- tool 1 -----------------------------------------------------------
    def fetch_job_posting(self, url: str) -> dict[str, Any]:
        return self.fetcher(url).to_dict()

    # --- tool 2 -----------------------------------------------------------
    def score_cv_match(self, job_description: str, cv_text: str | None = None) -> dict[str, Any]:
        return score_match(self._cv(cv_text), job_description).to_dict()

    # --- tool 3 -----------------------------------------------------------
    def save_application(self, company: str, title: str, url: str | None = None,
                         status: str = "saved", match_score: int | None = None,
                         notes: str | None = None, location: str | None = None,
                         description: str | None = None,
                         match: dict | None = None) -> dict[str, Any]:
        return self.store.save_application(company, title, url, status, match_score, notes,
                                           location, description, match)

    def analyze(self, url: str | None = None, company: str | None = None, title: str | None = None,
                text: str | None = None) -> dict[str, Any]:
        """Fetch (or take pasted text for) a posting and score it, without saving."""
        if url and not text:
            job = self.fetch_job_posting(url)
        else:
            if not text or not text.strip():
                raise InvalidInputError("Paste the job description, or give a link.")
            job = {"url": url or None, "title": title, "company": company,
                   "location": None, "text": text.strip(), "truncated": False}
        job["title"] = title or job.get("title")
        job["company"] = company or job.get("company")
        return {"job": job, "match": self.score_cv_match(job["text"])}

    def update_application_status(self, application_id: int, status: str,
                                  notes: str | None = None) -> dict[str, Any]:
        return self.store.update_status(application_id, status, notes)

    def list_applications(self, status: str | None = None) -> dict[str, Any]:
        return {"applications": self.store.list_applications(status), "counts": self.store.summary()}

    # --- cover letters (human in the loop) -------------------------------
    def draft_cover_letter(self, company: str, title: str, job_description: str,
                           application_id: int | None = None,
                           tone: str = "professional and warm") -> dict[str, Any]:
        body = self.writer.draft(self._cv(), company, title, job_description, tone)
        draft = self.store.add_letter_draft(company, title, body, application_id)
        log.info("Created cover letter draft %s", draft["id"])
        return {
            "draft_id": draft["id"],
            "status": "pending",
            "body": body,
            "next_step": "Show the draft to the user. Only call approve_cover_letter after they approve it.",
        }

    def approve_cover_letter(self, draft_id: int, edited_body: str | None = None) -> dict[str, Any]:
        letter = self.store.get_letter(draft_id)
        if letter["status"] != "pending":
            raise InvalidInputError(f"Draft {draft_id} was already {letter['status']}.")
        body = edited_body.strip() if edited_body and edited_body.strip() else letter["body"]
        path = write_letter_file(self.letters_dir, draft_id, letter["company"], letter["title"], body)
        updated = self.store.decide_letter(draft_id, "approved", body=body, file_path=str(path))
        log.info("Approved draft %s -> %s", draft_id, path)
        return {"draft_id": draft_id, "status": updated["status"], "file_path": str(path)}

    def reject_cover_letter(self, draft_id: int) -> dict[str, Any]:
        updated = self.store.decide_letter(draft_id, "rejected")
        return {"draft_id": draft_id, "status": updated["status"]}

    # --- finding jobs -----------------------------------------------------
    def search_jobs(self, query: str, location: str = "", remote_only: bool = False,
                    sources: list[str] | None = None) -> dict[str, Any]:
        """Search watched companies and job sites, ranked by CV match, 20 at a time."""
        return self.search.search(
            self._cv(), query, location, remote_only,
            companies=self.store.list_companies(),
            sources=sources or ["companies", "remotive", "adzuna"],
            exclude_urls=self.store.saved_urls(),
        )

    def more_jobs(self, search_id: str, offset: int) -> dict[str, Any]:
        return self.search.page(search_id, offset)

    def save_search_result(self, search_id: str, url: str, status: str = "saved") -> dict[str, Any]:
        job = self.search.get_result(search_id, url)
        match = {"score": job.score, "matched": job.matched, "missing": job.missing,
                 "summary": job.summary, "method": "skills"}
        return self.save_application(job.company, job.title, url=job.url, status=status,
                                     match_score=job.score, location=job.location,
                                     description=job.text, match=match)

    def watch_company(self, name_or_link: str) -> dict[str, Any]:
        found = self.search.detect_board(name_or_link)
        company = self.store.add_company(found["name"], found["board"], found["slug"])
        company["open_jobs"] = found["open_jobs"]
        return company
