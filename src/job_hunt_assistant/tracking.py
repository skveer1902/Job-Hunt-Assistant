"""Track applications from your inbox.

Reads application emails (confirmations, rejections, interview invites, offers)
and works out what happened, at which company and for which role. Rules are
plain regular expressions so every decision can be explained and tested.

Order of precedence: offer > rejection > interview > applied. Rejections often
start with "Thank you for applying", so they must win over confirmations.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from html import unescape

# --- what happened ----------------------------------------------------------

OFFER = re.compile(r"\b(pleased|happy|delighted|excited) to (extend|offer)\b|\boffer letter\b|\bjob offer\b|"
                   r"\bextend (you )?an offer\b", re.I)
REJECTED = re.compile(
    r"\bunfortunately\b|\bregret to inform\b|\bnot (to )?(be )?mov(e|ing) forward\b|\bwill not be (moving|proceeding)\b|"
    r"\bdecided (not )?to (move|proceed|go) forward with (other|another)\b|\bpursue other candidates\b|"
    r"\b(other|another) candidates? (whose|who)\b|\bunable to (proceed|move forward|offer)\b|"
    r"\bposition has (been|now been) filled\b|\bno longer (under consideration|being considered)\b|"
    r"\bnot (been )?selected\b|\bwon'?t be (moving|proceeding)\b|\bnot a match at this time\b",
    re.I,
)
INTERVIEW = re.compile(
    r"\binvit(e|ing) you to (an? |the )?(interview|phone screen|call|conversation|video)\b|\binterview invitation\b|"
    r"\b(like|love|want) to (schedule|set up|arrange|invite)\b|\bplease (select|choose|book|pick) a time\b|"
    r"\b(share|send|provide) (us )?your availability\b|\bmove you forward to the (next|interview)\b|"
    r"\bnext (round|step) (of|in) (the|our) (interview|hiring|recruiting) process\b|"
    r"\b(online|technical|coding) assessment\b|\bhackerrank\b|\bcodesignal\b|\bcodility\b",
    re.I,
)
APPLIED = re.compile(
    r"\bthank(s| you) for (applying|your application|submitting your application)\b|"
    r"\b(we('ve| have)|has been) received your application\b|\bapplication (has been |was )?(received|submitted)\b|"
    r"\bsuccessfully (submitted|received)\b|\bconfirmed your application\b|\bthank you for your interest in the\b",
    re.I,
)

# Senders that are job alerts or marketing, not applications.
IGNORE_SENDERS = re.compile(
    r"jobalerts-noreply@linkedin|jobs-noreply@linkedin|@ziprecruiter\.com|match\.indeed\.com|jm\.indeed\.com|"
    r"@jobright\.ai|messages-noreply@linkedin", re.I)
DIGEST_SUBJECT = re.compile(r"^\d+ (employers|companies) (confirmed|viewed)|unread messages", re.I)

# Applicant-tracking systems send on behalf of companies: their names aren't the employer.
ATS_DOMAINS = {"greenhouse-mail.io", "greenhouse.io", "myworkday.com", "workablemail.com", "ashbyhq.com",
               "lever.co", "hire.lever.co", "dayforce.com", "icims.com", "smartrecruiters.com", "trakstar.com",
               "jobvite.com", "successfactors.com", "taleo.net", "breezy.hr", "recruitee.com", "bamboohr.com",
               "wellfound.com", "hi.wellfound.com", "updates.haystackapp.io", "haystackapp.io", "rippling.com",
               "paylocity.com", "adp.com", "oraclecloud.com", "eightfold.ai", "phenom.com", "gmail.com"}
SENDER_NOISE = re.compile(r"\b(talent( acquisition)?|recruit(ing|ment|er)s?|careers?|hiring|team|jobs?|hr|"
                          r"people|no-?reply|notifications?|the)\b", re.I)

# --- role and company -------------------------------------------------------

# A role name never contains these little words, which stops a match from swallowing
# "applying to our ..." or "your interest in the ...".
_ROLE = r"(?P<role>(?:(?!\b(?:for|to|the|our|in|you|your|of|with|at|and giving)\b)[^.\n!]){3,90}?)"
ROLE_PATTERNS = [
    r"(?:position|role) of " + _ROLE + r"(?: at | with |\s*[.\n!]|$)",
    r"(?:for|to) (?:the |our |a )?" + _ROLE + r" (?:position|role|opening|job)\b",
    r"application for " + _ROLE + r" at ",
    r"interest in (?:the |our )?" + _ROLE + r" (?:position|role|opening|job)\b",
]
COMPANY_PATTERNS = [
    r"\bposition (?:at|with) (?P<co>[A-Z][\w&.,'’ -]{1,60}?)(?:[.!,\n]| we | and |$)",
    r"\brole at (?P<co>[A-Z][\w&.,'’ -]{1,60}?)(?:[.!,\n]| we | and |$)",
    r"\bapplication (?:to|with|for [^\n]{3,80}? at) (?P<co>[A-Z][\w&.,'’ -]{1,60}?)(?:[.!,\n]| we | and | successfully|$)",
    r"\b(?:interest in|joining|applying to) (?:joining )?(?P<co>[A-Z][\w&.,'’ -]{1,60}?)(?:[.!,\n]| and | we |$)",
    r"^(?P<co>[A-Z][\w&.,'’ -]{1,60}?) confirmed your application",
    r"\bYour (?P<co>[A-Z][\w&-]{1,40}) Application\b",
]
GENERIC_COMPANY = {"our team", "us", "the team", "our company", "the company", "the position", "the role", "this role"}
LEGAL_SUFFIX = re.compile(r"[,.]?\s+(inc|llc|ltd|plc|corp|corporation|co|company|gmbh|limited|l\.l\.c)\.?$", re.I)


@dataclass
class ApplicationEvent:
    kind: str                 # applied | rejected | interview | offer
    company: str | None
    role: str | None
    evidence: str             # the phrase that decided it, for display

    def to_dict(self) -> dict:
        return asdict(self)


def _clean(text: str) -> str:
    text = unescape(text or "").replace("’", "'")
    return re.sub(r"[ \t ‌͏]+", " ", text)


def _tidy(s: str | None) -> str | None:
    if not s:
        return None
    s = re.sub(r"\s+", " ", s).strip(" .,!:;-–—\"'“”")
    s = re.sub(r",?\s*\d{5,}$", "", s)   # trailing requisition numbers
    return s or None


def norm_company(name: str | None) -> str:
    name = _tidy(name) or ""
    name = LEGAL_SUFFIX.sub("", name)
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def company_from_sender(sender: str) -> str | None:
    """'Ramp Talent Team <no-reply@ashbyhq.com>' -> 'Ramp'; 'guidewire@myworkday.com' -> 'Guidewire'."""
    m = re.match(r'\s*"?([^"<]*?)"?\s*<([^>]+)>', sender or "")
    display, addr = (m.group(1), m.group(2)) if m else ("", sender or "")
    display = re.sub(r"\s*@\s*\w+$", "", display)  # "Medpace, Inc. @ icims"
    display = SENDER_NOISE.sub(" ", display)
    display = re.sub(r"\s+", " ", display).strip(" -|")
    if display and display.lower() not in {"wellfound", "haystack", "greenhouse", "workday", "linkedin"}:
        return display
    local, _, domain = addr.lower().partition("@")
    parts = domain.split(".")
    root = ".".join(parts[-2:])
    if root in ATS_DOMAINS or domain in ATS_DOMAINS:
        if root == "myworkday.com" and local and not re.match(r"(no-?reply|notifications?)$", local):
            return local.title()
        return None
    # workday.kla.com -> kla ; careers.example.com -> example
    name = parts[-2] if len(parts) >= 2 else parts[0]
    return name.upper() if len(name) <= 3 else name.title()


# A phrase inside a hypothetical describes what *might* happen, not what did:
# "If you are not selected, we'll keep your resume", "Selected candidates will move
# forward to the interview stage". Such matches are ignored.
HYPOTHETICAL = re.compile(
    r"\b(if|should|unless|in the event|in case|whether|once|selected candidates|qualified candidates|"
    r"candidates who|applicants who|those who|may|might|could)\b", re.I)


def _real_match(pattern: re.Pattern, text: str) -> re.Match | None:
    for m in pattern.finditer(text):
        start = max(text.rfind(".", 0, m.start()), text.rfind("\n", 0, m.start()),
                    text.rfind("!", 0, m.start()), text.rfind("?", 0, m.start()), text.rfind("•", 0, m.start()))
        clause = text[start + 1: m.start()]
        if not HYPOTHETICAL.search(clause):
            return m
    return None


def classify(sender: str, subject: str, body: str) -> ApplicationEvent | None:
    if IGNORE_SENDERS.search(sender or "") or DIGEST_SUBJECT.search(subject or ""):
        return None
    text = _clean(f"{subject}\n{body}")[:6000]
    kind, evidence = None, ""
    for name, pattern in (("offer", OFFER), ("rejected", REJECTED), ("interview", INTERVIEW), ("applied", APPLIED)):
        m = _real_match(pattern, text)
        if m:
            kind, evidence = name, m.group(0)
            break
    if not kind:
        return None
    role, company = extract_role(text), extract_company(text, subject, sender)
    if not company:
        return None
    return ApplicationEvent(kind, company, role, evidence)


def extract_role(text: str) -> str | None:
    m = re.search(r"^Indeed Application: (?P<role>[^\n]{3,90})$", text, re.M)
    if m:
        return _tidy(m.group("role"))
    # Wellfound: the role is the first bullet.
    m = re.search(r"submitted!.*?\n\s*\*\s*(?P<role>[^\n<]{3,90})", text, re.S)
    if m:
        return _tidy(m.group("role"))
    for pattern in ROLE_PATTERNS:
        m = re.search(pattern, text, re.I)
        if m:
            role = _tidy(m.group("role"))
            if role and len(role.split()) <= 14 and not re.match(r"(this|the|a|an|your|our)$", role, re.I):
                return role
    return None


def extract_company(text: str, subject: str, sender: str) -> str | None:
    # Subject lines are the most reliable place.
    for pattern in (r"(?:[Aa]pplying|[Aa]pplied|[Aa]pplication) (?:to|with) (?P<co>[A-Za-z0-9][\w&.,'’ -]{1,60}?)(?:!| successfully|$)",
                    r"position at (?P<co>[A-Z][\w&.,'’ -]{1,60}?)$",
                    r"^(?P<co>[A-Z][\w&.,'’ -]{1,60}?) confirmed your application",
                    r"^Your (?P<co>[A-Z][\w&-]{1,40}) Application",
                    r"^(?P<co>[A-Z][\w&.'’ -]{1,40}?) Application (?:Update|Received)",
                    r"(?:Received|Update) - (?P<co>[A-Z][\w&.'’ -]{1,40}?):"):
        m = re.search(pattern, (subject or "").strip())
        if m and _plausible_company(m.group("co")):
            return _tidy(m.group("co"))
    for pattern in COMPANY_PATTERNS:
        m = re.search(pattern, text, re.M)
        if m and _plausible_company(m.group("co")):
            co = _tidy(m.group("co"))
            if co and len(co.split()) <= 6:
                return co
    m = re.search(r" at (?P<co>[A-Z][\w&.,'’ -]{1,60}?)$", (subject or "").strip())
    if m and _plausible_company(m.group("co")):
        return _tidy(m.group("co"))
    if re.search(r"@indeed\.com", sender or "", re.I):
        return "Unknown employer (via Indeed)"
    return company_from_sender(sender)


LOCATION_WORDS = {
    "united kingdom", "united states", "usa", "us", "uk", "london", "new york", "remote", "india", "canada",
    "netherlands", "amsterdam", "germany", "berlin", "ireland", "dublin", "france", "paris", "singapore",
    "hyderabad", "bangalore", "bengaluru", "toronto", "san francisco", "seattle", "austin", "boston",
    "chicago", "charlotte", "europe", "emea", "hybrid", "onsite", "on-site"}


def _plausible_company(name: str | None) -> bool:
    """Reject generic words and places ('United Kingdom, London', 'Austin, TX')."""
    norm = norm_company(name)
    if not norm or norm in GENERIC_COMPANY:
        return False
    parts = [p.strip().lower() for p in re.split(r"[,/|-]", name or "") if p.strip()]
    if parts and all(p in LOCATION_WORDS or re.fullmatch(r"[a-z]{2}", p) for p in parts):
        return False
    return True


# Gmail search for application emails (alerts are excluded; classify() decides the rest).
TRACKING_QUERY = (
    '(subject:(application OR applying OR applied OR interview OR candidacy OR offer OR assessment) '
    'OR "thank you for applying" OR "thanks for applying" OR "received your application" '
    'OR "regret to inform" OR unfortunately) '
    "-from:(jobalerts-noreply@linkedin.com OR jobs-noreply@linkedin.com OR ziprecruiter.com "
    "OR match.indeed.com OR jobright.ai) -in:sent -in:chats"
)

STAGE_ORDER = {"saved": 0, "applied": 1, "interviewing": 2, "offer": 3}
EVENT_STATUS = {"applied": "applied", "interview": "interviewing", "offer": "offer", "rejected": "rejected"}


def next_status(current: str | None, event_kind: str) -> str | None:
    """The status an event moves an application to, or None if it shouldn't change.
    Never moves backwards (an old confirmation can't undo an interview)."""
    target = EVENT_STATUS[event_kind]
    if current is None:
        return target
    if current in ("withdrawn", "offer") or current == target:
        return None
    if target == "rejected":
        return "rejected"
    if current == "rejected":
        return None
    return target if STAGE_ORDER[target] > STAGE_ORDER.get(current, 0) else None
