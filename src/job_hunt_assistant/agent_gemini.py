"""Terminal chat using Gemini (free tier) instead of the Claude Agent SDK.

Gemini calls the same job hunt tools through function calling. Saving a cover
letter still asks you first.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from .agent import SYSTEM_PROMPT
from .errors import JobHuntError
from .tools import JobHuntTools

log = logging.getLogger(__name__)


def build_functions(tools: JobHuntTools, confirm: Callable[[str], bool]) -> list[Callable]:
    """Plain Python functions with type hints and docstrings: Gemini reads these as its tools."""

    def safe(fn: Callable[[], Any]) -> dict:
        try:
            return fn()
        except JobHuntError as exc:  # let the model see what went wrong and recover
            return {"error": str(exc)}

    def fetch_job_posting(url: str) -> dict:
        """Download a job posting from a public URL: title, company, location and description."""
        return safe(lambda: tools.fetch_job_posting(url))

    def score_cv_match(job_description: str) -> dict:
        """Score 0-100 how well the user's CV matches a job description, with matched skills and gaps."""
        return safe(lambda: tools.score_cv_match(job_description))

    def save_application(company: str, title: str, url: str = "", status: str = "saved",
                         match_score: int = -1) -> dict:
        """Save a job to the tracker. status: saved, applied, interviewing, offer, rejected or withdrawn."""
        return safe(lambda: tools.save_application(company, title, url or None, status,
                                                   None if match_score < 0 else match_score))

    def update_application_status(application_id: int, status: str) -> dict:
        """Change an application's status."""
        return safe(lambda: tools.update_application_status(application_id, status))

    def list_applications() -> dict:
        """List tracked applications with counts per status."""
        return safe(lambda: tools.list_applications())

    def search_jobs(query: str, location: str = "", remote_only: bool = False) -> dict:
        """Search job openings ranked by CV match; returns the best 20 and a search_id."""
        return safe(lambda: tools.search_jobs(query, location, remote_only))

    def more_jobs(search_id: str, offset: int) -> dict:
        """The next 20 results of a search (offset 20, 40, ...)."""
        return safe(lambda: tools.more_jobs(search_id, offset))

    def list_email_jobs(offset: int = 0) -> dict:
        """Best-fitting jobs found in the user's job alert emails, 20 at a time."""
        return safe(lambda: tools.email_jobs(offset))

    def draft_cover_letter(company: str, title: str, job_description: str) -> dict:
        """Draft a cover letter from the user's CV. It stays a pending draft until approved."""
        return safe(lambda: tools.draft_cover_letter(company, title, job_description))

    def approve_cover_letter(draft_id: int) -> dict:
        """Save a pending cover letter as final. The user is asked to confirm first."""
        if not confirm(f"Save cover letter draft {draft_id} as final?"):
            return {"error": "The user did not approve this draft. Ask what to change."}
        return safe(lambda: tools.approve_cover_letter(draft_id))

    return [fetch_job_posting, score_cv_match, save_application, update_application_status,
            list_applications, search_jobs, more_jobs, list_email_jobs, draft_cover_letter,
            approve_cover_letter]


def ask_in_terminal(question: str) -> bool:
    return input(f"\n{question} [y/N] ").strip().lower() in ("y", "yes")


def chat(tools: JobHuntTools, first_prompt: str | None = None) -> None:
    from google.genai import types

    model = tools.ai.model("gemini")
    session = model.client.chats.create(
        model=model.model,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            tools=build_functions(tools, ask_in_terminal),
            automatic_function_calling=types.AutomaticFunctionCallingConfig(maximum_remote_calls=12),
        ),
    )
    prompt = first_prompt
    while True:
        if not prompt:
            try:
                prompt = input("\nyou> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if prompt.lower() in ("exit", "quit", ""):
                break
        try:
            reply = session.send_message(prompt)
            print(reply.text or "(no reply)", flush=True)
        except Exception as exc:
            text = str(exc)
            if "429" in text or "RESOURCE_EXHAUSTED" in text:
                print("Gemini's free daily limit is used up. Try again tomorrow, or switch to Claude.")
            else:
                print(f"Gemini error: {exc}")
        prompt = None
