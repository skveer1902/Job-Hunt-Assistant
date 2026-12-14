import pytest

from job_hunt_assistant.errors import InvalidInputError
from job_hunt_assistant.matcher import find_skills, required_years, score_match

from .conftest import CV, JOB


def test_find_skills_handles_symbols_and_aliases():
    skills = find_skills("C++, C#, Node.js, k8s, Postgres and JavaScript")
    assert {"c++", "c#", "node.js", "kubernetes", "postgresql", "javascript"} <= skills


def test_java_is_not_found_inside_javascript():
    assert "java" not in find_skills("We use JavaScript and TypeScript")


def test_required_years():
    assert required_years("3+ years of Python and 5 years overall") == 5
    assert required_years("No experience needed") is None


def test_score_lists_matches_and_gaps():
    result = score_match(CV, JOB)
    assert result.method == "skills"
    assert {"python", "fastapi", "postgresql", "docker", "aws"} <= set(result.matched)
    assert {"kubernetes", "kafka", "django"} <= set(result.missing)
    assert 0 < result.score < 100
    assert result.required_years == 3
    assert "Gaps:" in result.summary


def test_perfect_match():
    assert score_match("Python and SQL", "Must know Python and SQL").score == 100


def test_keyword_fallback_for_non_tech_jobs():
    job = "Barista needed. Espresso, latte art, customer service, espresso machines."
    cv = "Two summers as a barista making espresso and latte art."
    result = score_match(cv, job)
    assert result.method == "keywords"
    assert "espresso" in result.matched


@pytest.mark.parametrize("cv,job", [("", "Python"), ("Python", "  ")])
def test_empty_inputs(cv, job):
    with pytest.raises(InvalidInputError):
        score_match(cv, job)
