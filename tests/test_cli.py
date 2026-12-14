import pytest

from job_hunt_assistant import cli
from job_hunt_assistant.db import ApplicationStore


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # no stray .env is loaded
    monkeypatch.setenv("JOBHUNT_DB_PATH", str(tmp_path / "cli.db"))
    monkeypatch.setenv("JOBHUNT_LETTERS_DIR", str(tmp_path / "letters"))
    return ApplicationStore(tmp_path / "cli.db")


def test_list_and_status(env, capsys):
    app = env.save_application("Acme", "Backend Engineer", match_score=72)
    assert cli.main(["list"]) == 0
    out = capsys.readouterr().out
    assert "Acme" in out and "72" in out and "saved: 1" in out

    assert cli.main(["status", str(app["id"]), "applied"]) == 0
    assert "is now 'applied'" in capsys.readouterr().out


def test_unknown_id_returns_error_code(env, capsys):
    assert cli.main(["status", "99", "applied"]) == 1
    assert "No application with id 99" in capsys.readouterr().err


def test_letters_approve(env, tmp_path, capsys):
    draft = env.add_letter_draft("Acme", "Engineer", "Dear Hiring Manager, hello.")
    assert cli.main(["letters", "pending"]) == 0
    assert "Acme" in capsys.readouterr().out
    assert cli.main(["letters", "approve", str(draft["id"])]) == 0
    assert "Saved to" in capsys.readouterr().out
    assert list((tmp_path / "letters").glob("*.md"))


def test_letters_needs_id(env, capsys):
    assert cli.main(["letters", "show"]) == 2
