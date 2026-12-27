"""Local web interface: a small JSON API plus one static page.

Start it with `jobhunt ui`. It listens on 127.0.0.1 only, and rejects requests
whose Host header isn't local, so other websites can't reach it through your
browser (DNS rebinding) and nothing is exposed to your network.
"""

from __future__ import annotations

import logging
from importlib import resources
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from .db import STATUSES
from .errors import ConfigError, InvalidInputError, JobHuntError, NotFoundError
from .tools import JobHuntTools

log = logging.getLogger(__name__)

LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


class AnalyzeIn(BaseModel):
    url: str | None = None
    company: str | None = None
    title: str | None = None
    text: str | None = None


class ApplicationIn(BaseModel):
    company: str
    title: str
    url: str | None = None
    status: str = "saved"
    match_score: int | None = None
    notes: str | None = None
    location: str | None = None
    description: str | None = None
    match: dict | None = None


class ApplicationPatch(BaseModel):
    status: str | None = None
    notes: str | None = None


class DraftIn(BaseModel):
    tone: str = Field(default="professional and warm", max_length=80)


class ApproveIn(BaseModel):
    edited_body: str | None = None


class SearchIn(BaseModel):
    query: str
    location: str = ""
    remote_only: bool = False
    sources: list[str] = ["companies", "remotive", "adzuna"]


class SaveResultIn(BaseModel):
    search_id: str
    url: str
    status: str = "saved"


class CompanyIn(BaseModel):
    name_or_link: str


class ProfileIn(BaseModel):
    values: dict[str, str] | None = None
    custom: list[dict[str, str]] | None = None


class AIIn(BaseModel):
    provider: str


class TrackingSettingsIn(BaseModel):
    goal: int | None = None
    follow_up_days: int | None = None
    days: int | None = None


class EmailSettingsIn(BaseModel):
    roles: list[str] | None = None
    skip_senior: bool | None = None
    min_fit: int | None = None
    days: int | None = None


def _code_fingerprint() -> float:
    """Newest modification time of the app's own code files."""
    from pathlib import Path

    root = Path(__file__).parent
    try:
        return max(p.stat().st_mtime for p in root.rglob("*") if p.suffix in (".py", ".html"))
    except (ValueError, OSError):
        return 0.0


def create_app(tools: JobHuntTools, has_api_key: bool, profile_path: str = "data/profile.json",
               allowed_hosts: set[str] | None = None) -> FastAPI:
    app = FastAPI(title="Job Hunt Assistant", docs_url=None, redoc_url=None)
    from .profile import Profile

    profile = Profile(profile_path)
    started_with = _code_fingerprint()
    hosts = allowed_hosts or LOCAL_HOSTS

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        host = (request.headers.get("host") or "").rsplit(":", 1)[0].lower()
        if host.startswith("[") and "]" in host:
            host = host[: host.index("]") + 1]
        if host not in hosts:
            return JSONResponse({"error": "This app only accepts local requests."}, status_code=403)
        return await call_next(request)

    @app.exception_handler(JobHuntError)
    async def job_hunt_error(request: Request, exc: JobHuntError):
        code = 404 if isinstance(exc, NotFoundError) else 400
        return JSONResponse({"error": str(exc)}, status_code=code)

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return resources.files("job_hunt_assistant").joinpath("static/index.html").read_text("utf-8")

    @app.get("/api/status")
    def status() -> dict[str, Any]:
        try:
            tools._cv()
            has_cv = True
        except ConfigError:
            has_cv = False
        ai = tools.ai.status() if tools.ai else None
        key_for_current = (next(p["has_key"] for p in ai["providers"] if p["id"] == ai["current"])
                           if ai else has_api_key)
        return {"has_api_key": key_for_current, "ai": ai, "has_cv": has_cv, "statuses": list(STATUSES),
                # True when the app's code was updated after this server started: the page
                # then asks you to restart, since new pages may need new server features.
                "restart_needed": _code_fingerprint() != started_with,
                "has_adzuna": tools.search.has_adzuna}

    @app.get("/api/applications")
    def list_applications(status: str | None = None) -> dict[str, Any]:
        return tools.list_applications(status)

    @app.get("/api/applications/{app_id}")
    def get_application(app_id: int) -> dict[str, Any]:
        app_ = tools.store.get_application(app_id)
        app_["letters"] = tools.store.list_letters(application_id=app_id)
        return app_

    @app.post("/api/analyze")
    def analyze(body: AnalyzeIn) -> dict[str, Any]:
        return tools.analyze(body.url, body.company, body.title, body.text)

    @app.post("/api/applications")
    def save_application(body: ApplicationIn) -> dict[str, Any]:
        return tools.save_application(**body.model_dump())

    @app.patch("/api/applications/{app_id}")
    def update_application(app_id: int, body: ApplicationPatch) -> dict[str, Any]:
        result = tools.store.get_application(app_id)
        if body.notes is not None:
            result = tools.store.update_notes(app_id, body.notes)
        if body.status and body.status != result["status"]:
            result = tools.update_application_status(app_id, body.status)
        return result

    @app.delete("/api/applications/{app_id}")
    def delete_application(app_id: int) -> dict[str, Any]:
        tools.store.delete_application(app_id)
        return {"deleted": app_id}

    @app.post("/api/applications/{app_id}/letters")
    def draft_letter(app_id: int, body: DraftIn) -> dict[str, Any]:
        app_ = tools.store.get_application(app_id)
        description = app_.get("description") or app_.get("notes") or ""
        if not description.strip():
            raise JobHuntError("This job has no saved description to write a letter from.")
        return tools.draft_cover_letter(app_["company"], app_["title"], description,
                                        application_id=app_id, tone=body.tone)

    @app.post("/api/letters/{draft_id}/approve")
    def approve_letter(draft_id: int, body: ApproveIn) -> dict[str, Any]:
        return tools.approve_cover_letter(draft_id, body.edited_body)

    @app.post("/api/letters/{draft_id}/reject")
    def reject_letter(draft_id: int) -> dict[str, Any]:
        return tools.reject_cover_letter(draft_id)

    @app.post("/api/search")
    def search(body: SearchIn) -> dict[str, Any]:
        return tools.search_jobs(body.query, body.location, body.remote_only, body.sources)

    @app.get("/api/search/{search_id}")
    def search_page(search_id: str, offset: int = 0) -> dict[str, Any]:
        return tools.more_jobs(search_id, offset)

    @app.post("/api/search/save")
    def save_result(body: SaveResultIn) -> dict[str, Any]:
        return tools.save_search_result(body.search_id, body.url, body.status)

    # ---- jobs from email alerts
    @app.get("/api/email/settings")
    def email_settings() -> dict[str, Any]:
        return tools.email_settings()

    @app.put("/api/email/settings")
    def save_email_settings(body: EmailSettingsIn) -> dict[str, Any]:
        return tools.save_email_settings(body.roles, body.skip_senior, body.min_fit, body.days)

    @app.post("/api/email/connect")
    def connect_gmail() -> dict[str, Any]:
        tools.gmail.connect()  # opens Google's sign-in page in the browser
        return tools.email_settings()

    @app.post("/api/email/disconnect")
    def disconnect_gmail() -> dict[str, Any]:
        tools.gmail.disconnect()
        return tools.email_settings()

    @app.post("/api/email/check")
    def check_email() -> dict[str, Any]:
        return tools.check_email()

    @app.get("/api/email/jobs")
    def email_jobs(offset: int = 0, show_all: bool = False, priority: str = "", place: str = "",
                   day: str = "", tz_offset: int = 0) -> dict[str, Any]:
        if priority not in ("", "high", "medium", "low"):
            raise InvalidInputError("Priority must be high, medium or low.")
        return tools.email_jobs(offset, show_all, priority=priority, place=place[:80], day=day[:10],
                                tz_offset_minutes=max(-840, min(840, tz_offset)))

    @app.post("/api/email/jobs/{job_id}/add")
    def add_email_job(job_id: int) -> dict[str, Any]:
        return tools.add_email_job(job_id)

    @app.post("/api/email/jobs/{job_id}/dismiss")
    def dismiss_email_job(job_id: int) -> dict[str, Any]:
        return tools.dismiss_email_job(job_id)

    # ---- my details (copy into application forms)
    @app.get("/api/profile")
    def get_profile() -> dict[str, Any]:
        return profile.load()

    @app.put("/api/profile")
    def save_profile(body: ProfileIn) -> dict[str, Any]:
        return profile.save(body.values, body.custom)

    # ---- split view: can this job page be shown inside the app?
    @app.get("/api/embed-check")
    def embed(url: str) -> dict[str, Any]:
        from .fetcher import embed_check

        return embed_check(url)

    # ---- which AI writes cover letters
    @app.get("/api/ai")
    def ai_status() -> dict[str, Any]:
        if not tools.ai:
            raise JobHuntError("AI choice isn't available in this setup.")
        return tools.ai.status()

    @app.put("/api/ai")
    def ai_select(body: AIIn) -> dict[str, Any]:
        if not tools.ai:
            raise JobHuntError("AI choice isn't available in this setup.")
        return tools.ai.select(body.provider)

    # ---- tracker
    @app.get("/api/stats")
    def stats(tz_offset: int = 0) -> dict[str, Any]:
        return tools.stats(tz_offset_minutes=max(-840, min(840, tz_offset)))

    @app.put("/api/tracking/settings")
    def tracking_settings(body: TrackingSettingsIn) -> dict[str, Any]:
        return tools.save_tracking_settings(body.goal, body.follow_up_days, body.days)

    @app.get("/api/companies")
    def companies() -> list[dict[str, Any]]:
        return tools.store.list_companies()

    @app.post("/api/companies")
    def add_company(body: CompanyIn) -> dict[str, Any]:
        return tools.watch_company(body.name_or_link)

    @app.delete("/api/companies/{company_id}")
    def remove_company(company_id: int) -> dict[str, Any]:
        tools.store.remove_company(company_id)
        return {"deleted": company_id}

    return app


def run(tools: JobHuntTools, has_api_key: bool, port: int = 8765, open_browser: bool = True) -> None:
    import threading
    import webbrowser

    import uvicorn

    url = f"http://127.0.0.1:{port}"
    if open_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    print(f"Job Hunt Assistant is running at {url}  (press Ctrl+C to stop)")
    uvicorn.run(create_app(tools, has_api_key), host="127.0.0.1", port=port, log_level="warning")
