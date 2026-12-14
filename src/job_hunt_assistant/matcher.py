"""Score how well a CV matches a job posting.

This is deliberately deterministic (no LLM call): the same inputs always give
the same score, it is fast and free, and it can be unit-tested. Claude then
uses the structured result (matched and missing skills) to give nuanced advice.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass, field

from .errors import InvalidInputError

# Canonical skill -> spellings to look for. Extend this for your field.
SKILLS: dict[str, tuple[str, ...]] = {
    # languages
    "python": ("python",),
    "java": ("java",),
    "javascript": ("javascript", "js", "ecmascript"),
    "typescript": ("typescript", "ts"),
    "c++": ("c++", "cpp"),
    "c#": ("c#", "csharp"),
    "go": ("golang",),
    "rust": ("rust",),
    "kotlin": ("kotlin",),
    "swift": ("swift",),
    "ruby": ("ruby",),
    "php": ("php",),
    "scala": ("scala",),
    "sql": ("sql",),
    "bash": ("bash", "shell scripting"),
    # web & backend
    "react": ("react", "react.js", "reactjs"),
    "angular": ("angular",),
    "vue": ("vue", "vue.js", "vuejs"),
    "node.js": ("node.js", "nodejs", "node"),
    "django": ("django",),
    "flask": ("flask",),
    "fastapi": ("fastapi",),
    "spring": ("spring boot", "spring"),
    ".net": (".net", "dotnet"),
    "rest api": ("rest api", "rest apis", "restful", "rest"),
    "graphql": ("graphql",),
    "microservices": ("microservices", "microservice"),
    # data
    "postgresql": ("postgresql", "postgres"),
    "mysql": ("mysql",),
    "mongodb": ("mongodb", "mongo"),
    "redis": ("redis",),
    "sqlite": ("sqlite",),
    "spark": ("spark", "pyspark"),
    "kafka": ("kafka",),
    "airflow": ("airflow",),
    "pandas": ("pandas",),
    "numpy": ("numpy",),
    "etl": ("etl", "data pipelines", "data pipeline"),
    # cloud & devops
    "aws": ("aws", "amazon web services"),
    "azure": ("azure",),
    "gcp": ("gcp", "google cloud"),
    "docker": ("docker", "containers"),
    "kubernetes": ("kubernetes", "k8s"),
    "terraform": ("terraform",),
    "ci/cd": ("ci/cd", "continuous integration", "github actions", "jenkins"),
    "linux": ("linux",),
    "git": ("git", "github", "gitlab"),
    # AI / ML
    "machine learning": ("machine learning", "ml"),
    "deep learning": ("deep learning",),
    "pytorch": ("pytorch",),
    "tensorflow": ("tensorflow",),
    "scikit-learn": ("scikit-learn", "sklearn"),
    "nlp": ("nlp", "natural language processing"),
    "computer vision": ("computer vision",),
    "llm": ("llm", "llms", "large language models", "large language model", "generative ai", "genai"),
    "rag": ("rag", "retrieval-augmented generation", "retrieval augmented generation"),
    "prompt engineering": ("prompt engineering",),
    "mcp": ("mcp", "model context protocol"),
    "ai agents": ("ai agents", "agentic", "agents sdk", "agent sdk"),
    "reinforcement learning": ("reinforcement learning",),
    # practices
    "testing": ("unit testing", "pytest", "test-driven", "tdd", "automated testing"),
    "agile": ("agile", "scrum"),
    "system design": ("system design", "distributed systems"),
    "security": ("security", "owasp"),
}

_STOPWORDS = set(
    """a an and are as at be by for from has have in is it its of on or our that the
    their this to we will with you your they them who what which work working team
    role job about all also can more other such than these those using use used
    experience years year ability strong excellent good great new including within
    across help build building must should would well like etc ideal candidate""".split()
)


def _pattern(alias: str) -> re.Pattern:
    # Word-ish boundaries that still work for "c++", "c#", ".net", "node.js".
    return re.compile(rf"(?<![\w+#.]){re.escape(alias)}(?![\w+#])", re.IGNORECASE)


_SKILL_PATTERNS = {skill: [_pattern(a) for a in aliases] for skill, aliases in SKILLS.items()}


def find_skills(text: str) -> set[str]:
    return {
        skill
        for skill, patterns in _SKILL_PATTERNS.items()
        if any(p.search(text) for p in patterns)
    }


def required_years(text: str) -> int | None:
    """Largest 'N+ years' figure mentioned in the posting, if any."""
    found = [int(n) for n in re.findall(r"(\d{1,2})\s*\+?\s*(?:or more\s+)?years?", text, re.IGNORECASE)]
    found = [n for n in found if 0 < n <= 30]
    return max(found) if found else None


def _keywords(text: str, top: int = 25) -> list[str]:
    words = re.findall(r"[a-zA-Z][a-zA-Z+#.\-]{2,}", text.lower())
    counts = Counter(w.strip(".-") for w in words if w not in _STOPWORDS)
    return [w for w, _ in counts.most_common(top)]


@dataclass
class MatchResult:
    score: int
    method: str
    matched: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    required_years: int | None = None
    summary: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def score_match(cv_text: str, job_text: str) -> MatchResult:
    if not cv_text or not cv_text.strip():
        raise InvalidInputError("The CV text is empty.")
    if not job_text or not job_text.strip():
        raise InvalidInputError("The job description is empty.")

    years = required_years(job_text)
    job_skills = find_skills(job_text)

    if job_skills:
        cv_skills = find_skills(cv_text)
        matched = sorted(job_skills & cv_skills)
        missing = sorted(job_skills - cv_skills)
        method = "skills"
    else:
        # No known skills in the posting (e.g. a non-tech role): fall back to
        # overlap of the posting's most frequent keywords.
        keywords = _keywords(job_text)
        cv_lower = cv_text.lower()
        matched = sorted(k for k in keywords if k in cv_lower)
        missing = sorted(k for k in keywords if k not in cv_lower)
        method = "keywords"

    total = len(matched) + len(missing)
    score = round(100 * len(matched) / total) if total else 0

    if score >= 75:
        verdict = "Strong match"
    elif score >= 50:
        verdict = "Partial match"
    else:
        verdict = "Weak match"
    summary = f"{verdict}: {len(matched)} of {total} {method} found in your CV."
    if missing:
        summary += f" Gaps: {', '.join(missing[:8])}."
    if years:
        summary += f" The posting asks for about {years}+ years of experience."

    return MatchResult(score=score, method=method, matched=matched, missing=missing,
                       required_years=years, summary=summary)
