"""Your application details, ready to copy into job application forms.

Kept in data/profile.json on your computer (git-ignored), never uploaded.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .errors import InvalidInputError

# (group, key, label, hint) in the order application forms usually ask.
FIELDS: list[tuple[str, str, str, str]] = [
    ("Basics", "full_name", "Full name", ""),
    ("Basics", "first_name", "First name", ""),
    ("Basics", "middle_name", "Middle name", ""),
    ("Basics", "last_name", "Last name", ""),
    ("Basics", "preferred_name", "Preferred name", ""),
    ("Basics", "pronouns", "Pronouns", "Optional"),
    ("Contact", "email", "Email", ""),
    ("Contact", "phone", "Phone", "e.g. +1 704 555 0123"),
    ("Contact", "street", "Street address", ""),
    ("Contact", "city", "City", ""),
    ("Contact", "state", "State", ""),
    ("Contact", "zip", "ZIP code", ""),
    ("Contact", "country", "Country", ""),
    ("Links", "linkedin", "LinkedIn", ""),
    ("Links", "github", "GitHub", ""),
    ("Links", "portfolio", "Portfolio or website", ""),
    ("Work", "current_title", "Current job title", ""),
    ("Work", "current_company", "Current company", ""),
    ("Work", "years_experience", "Years of experience", ""),
    ("Work", "salary", "Expected salary", "e.g. $95,000 to $110,000"),
    ("Work", "start_date", "Earliest start date or notice period", ""),
    ("Work", "relocate", "Willing to relocate?", "Yes / No"),
    ("Work", "work_mode", "Remote, hybrid or on-site preference", ""),
    ("Eligibility", "authorized_us", "Authorized to work in the US?", "Yes / No"),
    ("Eligibility", "sponsorship", "Will you need visa sponsorship?", "Yes / No"),
    ("Eligibility", "visa_status", "Visa or work status", "e.g. F-1 OPT, STEM OPT, H-1B, citizen"),
    ("Education", "school", "School (highest degree)", ""),
    ("Education", "degree", "Degree", ""),
    ("Education", "major", "Major", ""),
    ("Education", "gpa", "GPA", ""),
    ("Education", "grad_date", "Graduation date", ""),
    ("Education", "school_2", "Previous school", ""),
    ("Education", "degree_2", "Previous degree", ""),
    ("Education", "grad_date_2", "Previous graduation date", ""),
    ("Short answers", "summary", "About me (2 to 3 sentences)", ""),
    ("Short answers", "how_heard", "How did you hear about us?", "e.g. LinkedIn"),
    ("Voluntary self-identification", "gender", "Gender", "Optional"),
    ("Voluntary self-identification", "ethnicity", "Race or ethnicity", "Optional"),
    ("Voluntary self-identification", "veteran", "Veteran status", "Optional"),
    ("Voluntary self-identification", "disability", "Disability status", "Optional"),
]
KEYS = {f[1] for f in FIELDS}
MAX_VALUE = 2000
MAX_CUSTOM = 40


class Profile:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    def load(self) -> dict[str, Any]:
        data: dict[str, Any] = {}
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                data = {}
        values = {k: str(v) for k, v in (data.get("values") or {}).items() if k in KEYS}
        custom = [c for c in (data.get("custom") or []) if isinstance(c, dict) and c.get("label")]
        return {
            "fields": [{"group": g, "key": k, "label": l, "hint": h, "value": values.get(k, "")}
                       for g, k, l, h in FIELDS],
            "custom": [{"label": str(c["label"]), "value": str(c.get("value", ""))} for c in custom],
        }

    def save(self, values: dict[str, Any] | None = None,
             custom: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        current = self.load()
        merged = {f["key"]: f["value"] for f in current["fields"]}
        for key, value in (values or {}).items():
            if key not in KEYS:
                raise InvalidInputError(f"Unknown field '{key}'.")
            merged[key] = str(value or "").strip()[:MAX_VALUE]
        new_custom = current["custom"]
        if custom is not None:
            new_custom = []
            for c in custom[:MAX_CUSTOM]:
                label = str(c.get("label", "")).strip()[:80]
                if label:
                    new_custom.append({"label": label, "value": str(c.get("value", "")).strip()[:MAX_VALUE]})
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"values": {k: v for k, v in merged.items() if v}, "custom": new_custom}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)
        return self.load()
