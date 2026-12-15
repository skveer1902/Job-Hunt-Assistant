"""Draft tailored cover letters with the Claude API.

Drafts are never saved as final automatically: they are stored as 'pending'
and only written to disk after a human approves them.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from .errors import ConfigError, InvalidInputError, JobHuntError

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You write cover letters for a job seeker.

Rules:
- Use ONLY experience, skills and achievements that appear in the CV. Never invent
  employers, numbers, degrees or skills. If the CV lacks something the job asks for,
  do not claim it; focus on transferable strengths instead.
- 250 to 350 words, 3 to 4 short paragraphs, plain text, no placeholders like [Name]
  except for the hiring manager's name if unknown ("Dear Hiring Manager,").
- Open with why this specific role and company, connect 2 or 3 concrete CV
  achievements to the job's top requirements, and close with a confident call to action.
- Sound like a real person: no clichés such as "I am writing to express my interest".
- Output only the letter itself."""

MAX_JOB_CHARS = 12_000


class CoverLetterWriter:
    def __init__(self, client: Any = None, model: str = "claude-sonnet-5-5",
                 api_key: str | None = None, max_tokens: int = 1024):
        self._client = client
        self._api_key = api_key
        self.model = model
        self.max_tokens = max_tokens

    @property
    def client(self) -> Any:
        # Created lazily so the rest of the tools work without an API key.
        if self._client is None:
            if not self._api_key:
                raise ConfigError(
                    "ANTHROPIC_API_KEY is not set. Add it to your .env file to draft cover letters."
                )
            import anthropic

            self._client = anthropic.Anthropic(api_key=self._api_key)
        return self._client

    def draft(self, cv_text: str, company: str, title: str, job_description: str,
              tone: str = "professional and warm", llm: Any = None) -> str:
        """Write a draft. `llm` is the chosen provider's model (Gemini or Claude);
        without it the Claude client given to this writer is used."""
        for name, value in (("cv_text", cv_text), ("company", company), ("title", title),
                            ("job_description", job_description)):
            if not value or not value.strip():
                raise InvalidInputError(f"'{name}' must not be empty.")

        user = (
            f"Role: {title}\nCompany: {company}\nTone: {tone}\n\n"
            f"<job_description>\n{job_description[:MAX_JOB_CHARS]}\n</job_description>\n\n"
            f"<cv>\n{cv_text}\n</cv>\n\nWrite the cover letter."
        )
        if llm is not None:
            text = llm.complete(SYSTEM_PROMPT, user, self.max_tokens)
            if not text:
                raise JobHuntError("The AI returned an empty draft. Try again.")
            return text
        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": user}],
            )
        except JobHuntError:
            raise
        except Exception as exc:  # network, auth, rate limit...
            log.exception("Cover letter request failed")
            raise JobHuntError(f"The Claude API call failed: {exc.__class__.__name__}: {exc}")

        text = "".join(
            getattr(block, "text", "") for block in response.content
            if getattr(block, "type", None) == "text"
        ).strip()
        if not text:
            raise JobHuntError("Claude returned an empty draft. Try again.")
        return text


def slugify(value: str, max_len: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return (slug[:max_len].rstrip("-")) or "letter"


def write_letter_file(letters_dir: Path, draft_id: int, company: str, title: str, body: str) -> Path:
    letters_dir.mkdir(parents=True, exist_ok=True)
    path = letters_dir / f"{draft_id:03d}-{slugify(company)}-{slugify(title, 30)}.md"
    path.write_text(f"# Cover letter: {title} at {company}\n\n{body.strip()}\n", encoding="utf-8")
    return path
