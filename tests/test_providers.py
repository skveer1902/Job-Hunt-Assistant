from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from job_hunt_assistant.config import Settings
from job_hunt_assistant.errors import ConfigError, JobHuntError
from job_hunt_assistant.providers import AIChoice, GeminiModel

from .conftest import FakeClient

BASE = Settings(api_key=None, model="claude-x", db_path=Path("x.db"), cv_path=Path("cv.md"),
                letters_dir=Path("letters"), log_level="INFO")


class FakeGemini:
    def __init__(self, text="Dear Hiring Manager, from Gemini.", error=None):
        self.calls, self.text, self.error = [], text, error
        self.models = SimpleNamespace(generate_content=self._generate)

    def _generate(self, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "system": config.system_instruction})
        if self.error:
            raise self.error
        return SimpleNamespace(text=self.text)


def test_default_prefers_gemini_when_it_has_a_key(store):
    assert AIChoice(store, replace(BASE, gemini_api_key="g")).current() == "gemini"
    assert AIChoice(store, replace(BASE, api_key="c")).current() == "claude"
    assert AIChoice(store, BASE).current() == "gemini"          # no keys: suggest the free one


def test_choice_is_saved_and_reported(store):
    ai = AIChoice(store, replace(BASE, api_key="c", gemini_api_key="g"))
    assert ai.select("claude")["current"] == "claude"
    assert AIChoice(store, replace(BASE, gemini_api_key="g")).current() == "claude"   # remembered
    status = ai.status()
    assert {p["id"]: p["has_key"] for p in status["providers"]} == {"gemini": True, "claude": True}
    with pytest.raises(JobHuntError):
        ai.select("gpt")


def test_cover_letter_uses_the_selected_ai(tools, fake_client):
    gem = FakeGemini()
    tools.ai = AIChoice(tools.store, replace(BASE, gemini_api_key="g", gemini_model="gemini-3.5-flash-lite"),
                        clients={"gemini": gem, "claude": fake_client})
    tools.ai.select("gemini")
    draft = tools.draft_cover_letter("Acme", "Engineer", "Python role")
    assert draft["body"] == "Dear Hiring Manager, from Gemini."
    assert gem.calls[0]["model"] == "gemini-3.5-flash-lite" and "Never invent" in gem.calls[0]["system"]
    assert fake_client.messages.calls == []

    tools.ai.select("claude")
    tools.draft_cover_letter("Acme", "Engineer", "Python role")
    assert len(fake_client.messages.calls) == 1


def test_missing_key_message_names_the_free_option():
    with pytest.raises(ConfigError, match="aistudio.google.com"):
        GeminiModel(None, "gemini-3.5-flash-lite").complete("s", "u")


def test_free_limit_message():
    model = GeminiModel("k", "m", client=FakeGemini(error=RuntimeError("429 RESOURCE_EXHAUSTED")))
    with pytest.raises(JobHuntError, match="free daily limit"):
        model.complete("s", "u")


def test_placeholder_key_is_not_a_key(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "your-key-here")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    assert Settings.from_env(None).gemini_api_key is None


def test_gemini_chat_tools_ask_before_saving(tools):
    from job_hunt_assistant.agent_gemini import build_functions

    fns = {f.__name__: f for f in build_functions(tools, confirm=lambda q: False)}
    assert "search_jobs" in fns and fns["score_cv_match"]("Python")["score"] == 100
    draft = tools.store.add_letter_draft("Acme", "Eng", "Hello")
    assert "did not approve" in fns["approve_cover_letter"](draft["id"])["error"]
    assert "error" in fns["update_application_status"](999, "applied")   # errors come back, not crash
