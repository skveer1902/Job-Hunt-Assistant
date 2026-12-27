"""The tool logic, independent of MCP so it is easy to test and reuse."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from .config import Settings
from .cover_letter import CoverLetterWriter, write_letter_file
from .db import ApplicationStore
from .errors import ConfigError, InvalidInputError
from .fetcher import JobPosting, fetch_posting
from .matcher import score_match
from .search import JobSearch
from .providers import AIChoice
from .alerts import parse_email, rate
from .gmail import GmailReader
from .matcher import find_skills
from .tracking import classify, next_status, norm_company

log = logging.getLogger(__name__)


def priority_of(fit: int) -> str:
    return "high" if fit >= 70 else "medium" if fit >= 50 else "low"


US_STATES = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY "
                "NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split())


def place_of(location: str | None) -> str:
    """Group a job's location for the filter: 'Remote', a country, or a US state."""
    loc = re.sub(r"\([^)]*\)", "", location or "").strip()
    if not loc:
        return "Not listed"
    if re.search(r"\bremote\b", loc, re.I):
        return "Remote"
    loc = re.sub(r"\s+\d{5}(-\d{4})?\b", "", loc)          # "CA 94022" -> "CA"
    parts = [p.strip() for p in loc.split(",") if p.strip()]
    last = parts[-1] if parts else loc
    if last.upper() in ("US", "USA", "UNITED STATES", "UNITED STATES OF AMERICA"):
        last = parts[-2] if len(parts) > 1 else "United States"
    if last.upper() in US_STATES:
        return f"{last.upper()}, US"
    return last.title() if last.islower() or (last.isupper() and len(last) > 3) else last


def local_day(iso: str | None, tz_offset_minutes: int) -> str | None:
    if not iso:
        return None
    try:
        when = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return (when.astimezone(timezone.utc) + timedelta(minutes=tz_offset_minutes)).date().isoformat()


def email_facets(jobs: list[dict[str, Any]], tz_offset_minutes: int) -> dict[str, Any]:
    """What the filters can offer, with counts, from every job still to review."""
    from collections import Counter

    places = Counter(place_of(j["location"]) for j in jobs)
    days = Counter(d for d in (local_day(j["received_at"], tz_offset_minutes) for j in jobs) if d)
    prio = Counter(priority_of(j["fit"]) for j in jobs)
    return {"places": [{"value": p, "count": n} for p, n in
                       sorted(places.items(), key=lambda kv: (kv[0] in ("Remote",) and -1 or 0, -kv[1], kv[0]))],
            "days": [{"value": d, "count": n} for d, n in sorted(days.items(), reverse=True)],
            "priorities": {k: prio.get(k, 0) for k in ("high", "medium", "low")}}


class JobHuntTools:
    def __init__(
        self,
        store: ApplicationStore,
        cv_path: Path,
        letters_dir: Path,
        writer: CoverLetterWriter,
        fetcher: Callable[[str], JobPosting] = fetch_posting,
        search: JobSearch | None = None,
        gmail: GmailReader | None = None,
        ai: AIChoice | None = None,
    ):
        self.store = store
        self.cv_path = Path(cv_path)
        self.letters_dir = Path(letters_dir)
        self.writer = writer
        self.fetcher = fetcher
        self.search = search or JobSearch()
        self.ai = ai
        self.gmail = gmail or GmailReader(Path("data/gmail_credentials.json"), Path("data/gmail_token.json"))

    @classmethod
    def from_settings(cls, settings: Settings) -> "JobHuntTools":
        store = ApplicationStore(settings.db_path)
        return cls(
            store=store,
            ai=AIChoice(store, settings),
            cv_path=settings.cv_path,
            letters_dir=settings.letters_dir,
            writer=CoverLetterWriter(model=settings.model, api_key=settings.api_key),
            search=JobSearch(adzuna_id=settings.adzuna_id, adzuna_key=settings.adzuna_key,
                             adzuna_country=settings.adzuna_country),
            gmail=GmailReader(settings.gmail_credentials, settings.gmail_token),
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
                         match: dict | None = None, changed_at: str | None = None) -> dict[str, Any]:
        return self.store.save_application(company, title, url, status, match_score, notes,
                                           location, description, match, changed_at)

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
        """Change a status. Moving a card *back* (rejected -> applied, interviewing -> applied)
        is a correction: the wrong status is taken out of the history, so it no longer
        counts in the Tracker's numbers."""
        current = self.store.get_application(application_id)["status"]
        order = {"saved": 0, "applied": 1, "interviewing": 2, "offer": 3}
        backward = (current == "rejected" and status not in ("rejected", "withdrawn")) or (
            current in order and status in order and order[status] < order[current])
        if backward:
            kind = {"rejected": "rejected", "interviewing": "interview", "offer": "offer"}.get(current)
            remaining = self.store.undo_status(application_id, current, kind)
            if remaining and remaining[-1] == status:
                self.store.set_status_only(application_id, status)
                if notes is not None:
                    self.store.update_notes(application_id, notes)
                log.info("Application %s corrected from '%s' back to '%s'", application_id, current, status)
                return self.store.get_application(application_id)
        return self.store.update_status(application_id, status, notes)

    def list_applications(self, status: str | None = None) -> dict[str, Any]:
        return {"applications": self.store.list_applications(status), "counts": self.store.summary()}

    # --- cover letters (human in the loop) -------------------------------
    def draft_cover_letter(self, company: str, title: str, job_description: str,
                           application_id: int | None = None,
                           tone: str = "professional and warm") -> dict[str, Any]:
        llm = self.ai.model() if self.ai else None
        body = self.writer.draft(self._cv(), company, title, job_description, tone, llm=llm)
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

    # --- jobs from email alerts -------------------------------------------
    EMAIL_DEFAULTS = {"roles": [], "skip_senior": True, "min_fit": 40, "days": 7}

    def email_settings(self) -> dict[str, Any]:
        cfg = {k: self.store.get_setting(f"email.{k}", v) for k, v in self.EMAIL_DEFAULTS.items()}
        cfg["suggested_roles"] = [r for r in self.store.alert_names() if r not in cfg["roles"]]
        cfg["connected"] = self.gmail.connected
        cfg["has_credentials"] = self.gmail.has_credentials_file
        cfg["last_check"] = self.store.get_setting("email.last_check")
        return cfg

    def _roles(self) -> list[str]:
        roles = self.store.get_setting("email.roles", [])
        return roles or self.store.alert_names()  # until you choose, use your alert names

    def _cv_skills(self) -> set[str]:
        try:
            return find_skills(self._cv())
        except ConfigError:
            return set()

    def save_email_settings(self, roles: list[str] | None = None, skip_senior: bool | None = None,
                            min_fit: int | None = None, days: int | None = None) -> dict[str, Any]:
        if roles is not None:
            clean = []
            for r in roles:
                r = " ".join(str(r).split())[:80]
                if r and r.lower() not in {c.lower() for c in clean}:
                    clean.append(r)
            self.store.set_setting("email.roles", clean[:25])
        if skip_senior is not None:
            self.store.set_setting("email.skip_senior", bool(skip_senior))
        if min_fit is not None:
            self.store.set_setting("email.min_fit", max(0, min(100, int(min_fit))))
        if days is not None:
            self.store.set_setting("email.days", max(1, min(60, int(days))))
        self.rerate_email_jobs()
        return self.email_settings()

    def rerate_email_jobs(self) -> None:
        from .alerts import AlertJob

        roles, skills = self._roles(), self._cv_skills()
        skip = self.store.get_setting("email.skip_senior", True)
        for j in self.store.all_email_jobs():
            job = rate(AlertJob(j["source"], j["title"], j["company"], j["location"] or "", j["url"] or "",
                                j["snippet"] or ""), roles, skills, skip)
            self.store.update_email_job_fit(j["id"], job.fit, job.reasons, job.senior)

    def check_email(self, days: int | None = None) -> dict[str, Any]:
        """Read new job alerts and application emails: rate alert jobs, update your board."""
        result = self.check_alerts(days)
        result.update(self.track_applications())
        return result

    def check_alerts(self, days: int | None = None) -> dict[str, Any]:
        """Read new job alert emails, pull out the jobs and rate how well each fits."""
        days = days or self.store.get_setting("email.days", 7)
        skills = self._cv_skills()
        skip = self.store.get_setting("email.skip_senior", True)
        seen = self.store.seen_message_ids()
        emails = found = new = 0
        new_alert_names = False
        for mail in self.gmail.alert_emails(days=days, skip_ids=seen):
            emails += 1
            jobs = parse_email(mail.sender, mail.subject, mail.text)
            if any(j.alert_name and j.alert_name not in self.store.alert_names() for j in jobs):
                new_alert_names = True
            roles = self._roles()
            for job in jobs:
                rate(job, roles, skills, skip)
                found += 1
                if self.store.upsert_email_job(job.to_dict(), mail.received_at):
                    new += 1
            self.store.mark_message_seen(mail.id, len(jobs))
        if new_alert_names and not self.store.get_setting("email.roles", []):
            self.rerate_email_jobs()  # alert names act as your roles until you set your own
        self.store.set_setting("email.last_check", datetime.now(timezone.utc).isoformat(timespec="seconds"))
        log.info("Checked %s alert emails: %s jobs, %s new", emails, found, new)
        return {"emails_read": emails, "jobs_found": found, "new_jobs": new}

    def email_jobs(self, offset: int = 0, show_all: bool = False, priority: str = "",
                   place: str = "", day: str = "", tz_offset_minutes: int = 0,
                   limit: int = 20) -> dict[str, Any]:
        """Jobs from alert emails, best fit first, with optional filters:
        priority (high / medium / low), place (as listed in `facets`), and day
        (today / yesterday / week / YYYY-MM-DD, in the user's timezone)."""
        if not (priority or place or day):
            min_fit = 0 if show_all else self.store.get_setting("email.min_fit", 40)
            result = self.store.list_email_jobs(min_fit=min_fit, offset=offset, limit=limit)
            result["facets"] = email_facets(self.store.list_email_jobs(limit=10_000)["jobs"], tz_offset_minutes)
            return result
        everything = self.store.list_email_jobs(limit=10_000)["jobs"]
        min_fit = 0 if (show_all or priority) else self.store.get_setting("email.min_fit", 40)
        today = (datetime.now(timezone.utc) + timedelta(minutes=tz_offset_minutes)).date()

        def keep(j: dict[str, Any]) -> bool:
            if j["fit"] < min_fit or (priority and priority_of(j["fit"]) != priority):
                return False
            if place and place_of(j["location"]) != place:
                return False
            if day:
                d = local_day(j["received_at"], tz_offset_minutes)
                if d is None:
                    return False
                if day == "today" and d != today.isoformat():
                    return False
                if day == "yesterday" and d != (today - timedelta(days=1)).isoformat():
                    return False
                if day == "week" and d < (today - timedelta(days=6)).isoformat():
                    return False
                if day not in ("today", "yesterday", "week") and d != day:
                    return False
            return True

        kept = [j for j in everything if keep(j)]
        hidden = sum(1 for j in everything if j["fit"] < min_fit)
        offset = max(0, offset)
        return {"jobs": kept[offset: offset + limit], "total": len(kept), "hidden": hidden if not priority else 0,
                "offset": offset, "has_more": offset + limit < len(kept),
                "facets": email_facets(everything, tz_offset_minutes)}

    def add_email_job(self, job_id: int, status: str = "saved") -> dict[str, Any]:
        j = self.store.get_email_job(job_id)
        summary = f"Fit {j['fit']}/100 from the alert email: " + "; ".join(j["reasons"]) + \
                  ". Open the posting for the full description."
        app = self.save_application(
            j["company"], j["title"], url=j["url"], status=status, match_score=j["fit"],
            location=j["location"], description=j["snippet"] or None,
            notes=f"From a {j['source'].title()} alert" + (f" ({j['alert_name']})" if j["alert_name"] else ""),
            match={"score": j["fit"], "summary": summary, "matched": [], "missing": [], "method": "email"},
        )
        self.store.set_email_job_status(job_id, "added", app["id"])
        return app

    def dismiss_email_job(self, job_id: int) -> dict[str, Any]:
        self.store.set_email_job_status(job_id, "dismissed")
        return {"dismissed": job_id}

    # --- tracking applications from email ---------------------------------
    TRACKING_DEFAULTS = {"days": 30, "goal": 10, "follow_up_days": 14}

    def tracking_settings(self) -> dict[str, Any]:
        return {k: self.store.get_setting(f"tracking.{k}", v) for k, v in self.TRACKING_DEFAULTS.items()}

    def save_tracking_settings(self, goal: int | None = None, follow_up_days: int | None = None,
                               days: int | None = None) -> dict[str, Any]:
        if goal is not None:
            self.store.set_setting("tracking.goal", max(1, min(200, int(goal))))
        if follow_up_days is not None:
            self.store.set_setting("tracking.follow_up_days", max(3, min(60, int(follow_up_days))))
        if days is not None:
            self.store.set_setting("tracking.days", max(1, min(180, int(days))))
        return self.tracking_settings()

    def _find_application(self, company: str, role: str | None) -> dict[str, Any] | None:
        target = norm_company(company)
        if len(target) < 2:
            return None
        candidates = []
        for app in self.store.list_applications():
            name = norm_company(app["company"])
            if name == target or (min(len(name), len(target)) >= 4 and (name in target or target in name)):
                candidates.append(app)
        if not candidates:
            return None
        words = lambda t: set(re.findall(r"[a-z0-9]+", (t or "").lower())) - {"the", "and", "of", "a"}
        if role:
            want = words(role)
            known = [a for a in candidates if not a["title"].startswith("Role not in email")]
            unknown = [a for a in candidates if a["title"].startswith("Role not in email")]
            known.sort(key=lambda a: len(want & words(a["title"])), reverse=True)
            if known and len(want & words(known[0]["title"])) >= max(1, len(want) // 2):
                return known[0]
            return unknown[0] if unknown else None  # same company, different role: track separately
        return candidates[0]

    def apply_event(self, event, message_id: str, subject: str, received_at: str | None) -> str:
        """Update or create the application an email is about. Returns the action taken."""
        app = self._find_application(event.company, event.role)
        if app and event.role and app["title"].startswith("Role not in email"):
            self.store.save_application(app["company"], event.role, url=app["url"], status=app["status"])
        if app:
            target = next_status(app["status"], event.kind)
            if target:
                self.store.update_status(app["id"], target, changed_at=received_at)
                action = "updated"
            else:
                action = "no_change"
            app_id = app["id"]
        else:
            status = next_status(None, event.kind)
            created = self.store.save_application(
                event.company, event.role or "Role not in email", status=status,
                notes=f"Added from an email: {subject[:120]}", changed_at=received_at)
            app_id, action = created["id"], "created"
        self.store.add_event(message_id, action, event.kind, event.company, event.role, event.evidence,
                             subject, app_id, received_at)
        return action

    def track_applications(self, days: int | None = None) -> dict[str, Any]:
        days = days or self.store.get_setting("tracking.days", 30)
        seen = self.store.event_message_ids()
        mails = sorted(self.gmail.application_emails(days=days, skip_ids=seen),
                       key=lambda m: m.received_at or "")  # oldest first, so statuses move in order
        counts = {"created": 0, "updated": 0, "no_change": 0}
        for mail in mails:
            event = classify(mail.sender, mail.subject, mail.text)
            if not event:
                self.store.add_event(mail.id, "ignored", subject=mail.subject, received_at=mail.received_at)
                continue
            counts[self.apply_event(event, mail.id, mail.subject, mail.received_at)] += 1
        log.info("Application emails: %s", counts)
        return {"application_emails": len(mails), "applications_added": counts["created"],
                "applications_updated": counts["updated"]}

    def stats(self, tz_offset_minutes: int = 0, days: int = 30) -> dict[str, Any]:
        """Numbers for the Tracker page. tz_offset_minutes is the browser's offset from UTC
        (e.g. -300 for New York) so 'today' means your today."""
        tz = timezone(timedelta(minutes=tz_offset_minutes))
        now = datetime.now(tz)
        today = now.date()
        start = today - timedelta(days=days - 1)
        week_start = today - timedelta(days=today.weekday())

        def local_day(iso: str | None):
            if not iso:
                return None
            try:
                dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
            except ValueError:
                return None
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(tz).date()

        apps = {a["id"]: a for a in self.store.list_applications()}
        history: dict[int, list[dict]] = {}
        for h in self.store.all_history():
            history.setdefault(h["application_id"], []).append(h)

        series = {k: [0] * days for k in ("applied", "responses", "interviews", "alerts")}
        applied_ids, responded, interviewed, offers, response_days = set(), set(), set(), set(), []
        applied_today = applied_week = 0
        for app_id, rows in history.items():
            applied_at = next((r["changed_at"] for r in rows if r["status"] == "applied"), None)
            if not applied_at:
                # created straight into a later stage (e.g. first email was an interview invite)
                later = next((r for r in rows if r["status"] in ("interviewing", "offer", "rejected")), None)
                applied_at = later["changed_at"] if later else None
            if not applied_at:
                continue
            applied_ids.add(app_id)
            d = local_day(applied_at)
            if d:
                if start <= d <= today:
                    series["applied"][(d - start).days] += 1
                applied_today += d == today
                applied_week += d >= week_start
            first_reply = next((r for r in rows if r["status"] in ("interviewing", "offer", "rejected")), None)
            if first_reply:
                responded.add(app_id)
                d1, d2 = local_day(applied_at), local_day(first_reply["changed_at"])
                if d1 and d2 and d2 >= d1:
                    response_days.append((d2 - d1).days)
                rd = local_day(first_reply["changed_at"])
                if rd and start <= rd <= today:
                    series["responses"][(rd - start).days] += 1
            for r in rows:
                if r["status"] == "interviewing":
                    interviewed.add(app_id)
                    rd = local_day(r["changed_at"])
                    if rd and start <= rd <= today:
                        series["interviews"][(rd - start).days] += 1
                if r["status"] == "offer":
                    offers.add(app_id)
                    interviewed.add(app_id)

        alerts_today = alerts_week = 0
        for iso in self.store.email_job_dates():
            d = local_day(iso)
            if not d:
                continue
            if start <= d <= today:
                series["alerts"][(d - start).days] += 1
            alerts_today += d == today
            alerts_week += d >= week_start

        settings = self.tracking_settings()
        follow_ups = []
        for app_id in applied_ids:
            app = apps.get(app_id)
            if not app or app["status"] != "applied":
                continue
            last = local_day(history[app_id][-1]["changed_at"])
            if last and (today - last).days >= settings["follow_up_days"]:
                follow_ups.append({"id": app_id, "company": app["company"], "title": app["title"],
                                   "days": (today - last).days})
        follow_ups.sort(key=lambda f: -f["days"])

        n = len(applied_ids)
        rejected = sum(1 for i in applied_ids if apps.get(i, {}).get("status") == "rejected")
        active = sum(1 for i in applied_ids if apps.get(i, {}).get("status") in ("applied", "interviewing"))
        return {
            "today": today.isoformat(),
            "days": [(start + timedelta(days=i)).isoformat() for i in range(days)],
            "series": series,
            "applied_today": applied_today, "applied_week": applied_week,
            "alerts_today": alerts_today, "alerts_week": alerts_week,
            "goal": settings["goal"],
            "funnel": {"applied": n, "responded": len(responded), "interviewing": len(interviewed),
                       "offer": len(offers)},
            "rejected": rejected, "active": active,
            "response_rate": round(100 * len(responded) / n) if n else None,
            "interview_rate": round(100 * len(interviewed) / n) if n else None,
            "median_days_to_response": sorted(response_days)[len(response_days) // 2] if response_days else None,
            "follow_ups": follow_ups[:20], "follow_up_days": settings["follow_up_days"],
            "recent_updates": self.store.recent_events(25),
            "last_check": self.store.get_setting("email.last_check"),
        }
