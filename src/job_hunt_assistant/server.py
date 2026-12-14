"""MCP server exposing the job hunt tools over stdio.

Run with:  jobhunt serve   (or: python -m job_hunt_assistant.server)
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Any, Iterator

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from .config import Settings, setup_logging
from .errors import JobHuntError
from .tools import JobHuntTools

log = logging.getLogger(__name__)

INSTRUCTIONS = """Tools for a job search.
Typical flow: fetch_job_posting -> score_cv_match -> save_application.
Cover letters: draft_cover_letter creates a PENDING draft. Always show it to the user
and call approve_cover_letter only after they explicitly approve it."""


@contextmanager
def user_facing_errors() -> Iterator[None]:
    """Show our own error messages to the model; MCP hides unknown exceptions."""
    try:
        yield
    except JobHuntError as exc:
        log.warning("%s: %s", exc.__class__.__name__, exc)
        raise ToolError(str(exc)) from exc


READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False)
WRITES = ToolAnnotations(read_only_hint=False, destructive_hint=False)


def build_server(tools: JobHuntTools) -> MCPServer:
    mcp = MCPServer("job-hunt-assistant", instructions=INSTRUCTIONS)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
    def fetch_job_posting(url: str) -> dict[str, Any]:
        """Download a job posting from a public URL and return its title, company,
        location and clean description text."""
        with user_facing_errors():
            return tools.fetch_job_posting(url)

    @mcp.tool(annotations=READ_ONLY)
    def score_cv_match(job_description: str, cv_text: str | None = None) -> dict[str, Any]:
        """Score from 0 to 100 how well the user's CV matches a job description,
        listing matched skills and gaps. Uses the saved CV unless cv_text is given."""
        with user_facing_errors():
            return tools.score_cv_match(job_description, cv_text)

    @mcp.tool(annotations=WRITES)
    def save_application(company: str, title: str, url: str | None = None,
                         status: str = "saved", match_score: int | None = None,
                         notes: str | None = None) -> dict[str, Any]:
        """Save a job application to the tracker (updates it if the URL was saved before).
        status: saved, applied, interviewing, offer, rejected or withdrawn."""
        with user_facing_errors():
            return tools.save_application(company, title, url, status, match_score, notes)

    @mcp.tool(annotations=WRITES)
    def update_application_status(application_id: int, status: str,
                                  notes: str | None = None) -> dict[str, Any]:
        """Change an application's status and record it in its history."""
        with user_facing_errors():
            return tools.update_application_status(application_id, status, notes)

    @mcp.tool(annotations=READ_ONLY)
    def list_applications(status: str | None = None) -> dict[str, Any]:
        """List tracked applications, optionally filtered by status, with counts per status."""
        with user_facing_errors():
            return tools.list_applications(status)

    @mcp.tool(annotations=WRITES)
    def draft_cover_letter(company: str, title: str, job_description: str,
                           application_id: int | None = None,
                           tone: str = "professional and warm") -> dict[str, Any]:
        """Draft a tailored cover letter from the saved CV. The draft is stored as
        PENDING and is not final until the user approves it."""
        with user_facing_errors():
            return tools.draft_cover_letter(company, title, job_description, application_id, tone)

    @mcp.tool(annotations=WRITES)
    def approve_cover_letter(draft_id: int, edited_body: str | None = None) -> dict[str, Any]:
        """Approve a pending draft (optionally with the user's edits) and save it to a file.
        Only call this after the user has explicitly approved the draft."""
        with user_facing_errors():
            return tools.approve_cover_letter(draft_id, edited_body)

    @mcp.tool(annotations=WRITES)
    def reject_cover_letter(draft_id: int) -> dict[str, Any]:
        """Discard a pending cover letter draft."""
        with user_facing_errors():
            return tools.reject_cover_letter(draft_id)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
    def search_jobs(query: str, location: str = "", remote_only: bool = False) -> dict[str, Any]:
        """Search job openings at watched companies and on job sites, ranked by how well
        they match the user's CV. Returns the best 20; use more_jobs for the next 20.
        Jobs already in the tracker are left out."""
        with user_facing_errors():
            return tools.search_jobs(query, location, remote_only)

    @mcp.tool(annotations=READ_ONLY)
    def more_jobs(search_id: str, offset: int) -> dict[str, Any]:
        """Get the next 20 results of an earlier search_jobs call (offset 20, 40, ...)."""
        with user_facing_errors():
            return tools.more_jobs(search_id, offset)

    @mcp.tool(annotations=WRITES)
    def save_search_result(search_id: str, url: str, status: str = "saved") -> dict[str, Any]:
        """Add one search result to the tracker, with its match score and description."""
        with user_facing_errors():
            return tools.save_search_result(search_id, url, status)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=False, open_world_hint=True))
    def watch_company(name_or_careers_link: str) -> dict[str, Any]:
        """Add a company to the search watchlist. Finds its Greenhouse, Lever or Ashby job board
        from its name or a link to one of its job pages."""
        with user_facing_errors():
            return tools.watch_company(name_or_careers_link)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=False, open_world_hint=True))
    def check_email_alerts() -> dict[str, Any]:
        """Read new job alert emails (LinkedIn, Indeed, ZipRecruiter) from the user's Gmail,
        pull out the jobs and rate how well each fits their roles and CV. Needs Gmail connected
        in the web interface first."""
        with user_facing_errors():
            return tools.check_email()

    @mcp.tool(annotations=READ_ONLY)
    def list_email_jobs(offset: int = 0, show_all: bool = False) -> dict[str, Any]:
        """Jobs found in alert emails that fit the user best, 20 at a time (offset 0, 20, ...).
        show_all includes low-fit jobs that are normally hidden."""
        with user_facing_errors():
            return tools.email_jobs(offset, show_all)

    @mcp.tool(annotations=WRITES)
    def add_email_job(job_id: int) -> dict[str, Any]:
        """Add a job found in an alert email to the tracker."""
        with user_facing_errors():
            return tools.add_email_job(job_id)

    return mcp


def main() -> None:
    settings = Settings.from_env()
    setup_logging(settings.log_level)
    log.info("Starting job-hunt-assistant MCP server (db=%s)", settings.db_path)
    build_server(JobHuntTools.from_settings(settings)).run()  # stdio transport


if __name__ == "__main__":
    main()
