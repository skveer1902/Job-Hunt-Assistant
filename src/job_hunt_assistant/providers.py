"""Choose which AI writes for you: Gemini (has a free tier) or Claude.

Only two things in the app call an AI model: drafting cover letters and the
terminal chat. Everything else (CV scoring, job search, email parsing,
tracking) runs locally with no AI calls and costs nothing.
"""

from __future__ import annotations

import logging
from typing import Any, Protocol

from .errors import ConfigError, JobHuntError

log = logging.getLogger(__name__)

PROVIDERS = {
    "gemini": {"label": "Gemini", "key_env": "GEMINI_API_KEY",
               "key_url": "https://aistudio.google.com/apikey", "note": "free tier with daily limits"},
    "claude": {"label": "Claude", "key_env": "ANTHROPIC_API_KEY",
               "key_url": "https://console.anthropic.com/settings/keys", "note": "pay as you go"},
}


class TextModel(Protocol):
    name: str

    def complete(self, system: str, user: str, max_tokens: int = 1024) -> str: ...


class ClaudeModel:
    name = "claude"

    def __init__(self, api_key: str | None, model: str, client: Any = None):
        self.model, self._api_key, self._client = model, api_key, client

    @property
    def client(self):
        if self._client is None:
            if not self._api_key:
                raise ConfigError("ANTHROPIC_API_KEY is not set. Add it to your .env file, or switch the AI to Gemini.")
            import anthropic

            self._client = anthropic.Anthropic(api_key=self._api_key)
        return self._client

    def complete(self, system: str, user: str, max_tokens: int = 1024) -> str:
        try:
            response = self.client.messages.create(
                model=self.model, max_tokens=max_tokens, system=system,
                messages=[{"role": "user", "content": user}])
        except JobHuntError:
            raise
        except Exception as exc:
            log.exception("Claude request failed")
            raise JobHuntError(f"The Claude API call failed: {exc.__class__.__name__}: {exc}")
        return "".join(getattr(b, "text", "") for b in response.content
                       if getattr(b, "type", None) == "text").strip()


class GeminiModel:
    name = "gemini"

    def __init__(self, api_key: str | None, model: str, client: Any = None):
        self.model, self._api_key, self._client = model, api_key, client

    @property
    def client(self):
        if self._client is None:
            if not self._api_key:
                raise ConfigError("GEMINI_API_KEY is not set. Get a free key at https://aistudio.google.com/apikey "
                                  "and add it to your .env file, or switch the AI to Claude.")
            from google import genai

            self._client = genai.Client(api_key=self._api_key)
        return self._client

    def complete(self, system: str, user: str, max_tokens: int = 1024) -> str:
        from google.genai import types

        try:
            response = self.client.models.generate_content(
                model=self.model, contents=user,
                config=types.GenerateContentConfig(system_instruction=system, max_output_tokens=max_tokens))
        except JobHuntError:
            raise
        except Exception as exc:
            log.exception("Gemini request failed")
            text = str(exc)
            if "429" in text or "RESOURCE_EXHAUSTED" in text:
                raise JobHuntError("Gemini's free daily limit is used up. It resets tomorrow, "
                                   "or switch the AI to Claude for now.")
            raise JobHuntError(f"The Gemini API call failed: {exc.__class__.__name__}: {exc}")
        return (getattr(response, "text", None) or "").strip()


class AIChoice:
    """Which provider is selected (saved in the database) and which have keys."""

    def __init__(self, store, settings, clients: dict[str, Any] | None = None):
        self.store, self.settings, self.clients = store, settings, clients or {}

    def keys(self) -> dict[str, bool]:
        return {"gemini": bool(self.settings.gemini_api_key) or "gemini" in self.clients,
                "claude": bool(self.settings.api_key) or "claude" in self.clients}

    def current(self) -> str:
        chosen = self.store.get_setting("ai.provider") or self.settings.ai_provider
        if chosen in PROVIDERS:
            return chosen
        keys = self.keys()
        return "gemini" if keys["gemini"] or not keys["claude"] else "claude"

    def select(self, name: str) -> dict[str, Any]:
        if name not in PROVIDERS:
            raise JobHuntError(f"Unknown AI '{name}'. Choose one of: {', '.join(PROVIDERS)}.")
        self.store.set_setting("ai.provider", name)
        return self.status()

    def model(self, name: str | None = None) -> TextModel:
        name = name or self.current()
        if name == "claude":
            return ClaudeModel(self.settings.api_key, self.settings.model, self.clients.get("claude"))
        return GeminiModel(self.settings.gemini_api_key, self.settings.gemini_model, self.clients.get("gemini"))

    def status(self) -> dict[str, Any]:
        keys = self.keys()
        return {
            "current": self.current(),
            "providers": [{"id": k, **v, "has_key": keys[k],
                           "model": self.settings.gemini_model if k == "gemini" else self.settings.model}
                          for k, v in PROVIDERS.items()],
        }
