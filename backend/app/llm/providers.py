"""LLM provider adapters over plain HTTP (easy to mock, no SDK lock-in)."""

from __future__ import annotations

import re
import time
from typing import Protocol

import httpx

from app.config import Settings

RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 529}
THINKING_ALLOWANCE = 2048  # tokens reserved for Gemini models that cannot switch thinking off
_sleep = time.sleep  # patched in tests


class ProviderError(RuntimeError):
    def __init__(self, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class Provider(Protocol):
    name: str

    def complete(self, system: str, user: str, temperature: float, max_tokens: int) -> str: ...


class _HTTPProvider:
    name = "base"

    def __init__(self, timeout: float, max_retries: int) -> None:
        self.timeout = timeout
        self.max_retries = max_retries
        # Optional time.monotonic() value set by the router: never wait past it.
        self.deadline: float | None = None

    def _remaining(self) -> float | None:
        return None if self.deadline is None else self.deadline - time.monotonic()

    def _post(self, url: str, headers: dict, body: dict) -> dict:
        last: ProviderError | None = None
        for attempt in range(self.max_retries + 1):
            timeout = self.timeout
            remaining = self._remaining()
            if remaining is not None:
                if remaining < 1.0:
                    raise last or ProviderError(f"{self.name}: took too long", False)
                timeout = min(timeout, remaining)
            try:
                resp = httpx.post(url, headers=headers, json=body, timeout=timeout)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last = ProviderError(f"{self.name}: network error {type(exc).__name__}", True)
            else:
                if resp.status_code < 400:
                    try:
                        return resp.json()
                    except ValueError as exc:
                        raise ProviderError(f"{self.name}: non-JSON response", True) from exc
                retryable = resp.status_code in RETRYABLE_STATUS
                last = ProviderError(f"{self.name}: HTTP {resp.status_code}", retryable)
                if not retryable:
                    raise last
            if attempt < self.max_retries:
                pause = min(8.0, 0.75 * 2**attempt)
                remaining = self._remaining()
                if remaining is not None and remaining < pause + 1.0:
                    break  # no time left for another try
                _sleep(pause)
        raise last or ProviderError(f"{self.name}: no attempt made")


class OpenAICompatibleProvider(_HTTPProvider):
    """Groq, OpenAI and any OpenAI-compatible endpoint."""

    def __init__(self, name: str, base_url: str, api_key: str, model: str, **kw) -> None:
        super().__init__(**kw)
        self.name, self.base_url, self.api_key, self.model = name, base_url, api_key, model

    def complete(self, system: str, user: str, temperature: float, max_tokens: int) -> str:
        data = self._post(
            f"{self.base_url}/chat/completions",
            {"Authorization": f"Bearer {self.api_key}"},
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": temperature,
                "max_tokens": max_tokens,
                "response_format": {"type": "json_object"},
            },
        )
        try:
            return data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"{self.name}: malformed response", True) from exc


class GeminiProvider(_HTTPProvider):
    name = "gemini"

    def __init__(self, api_key: str, model: str, **kw) -> None:
        super().__init__(**kw)
        self.api_key, self.model = api_key, model

    def generation_config(self, temperature: float, max_tokens: int) -> dict:
        """Gemini 2.5+ models "think" first, and thinking tokens count against
        maxOutputTokens. Without a budget a long JSON answer can come back empty or cut off."""
        config: dict = {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
            "responseMimeType": "application/json",
        }
        model = self.model.lower()
        if "2.5" in model and "flash" in model:
            config["thinkingConfig"] = {"thinkingBudget": 0}  # flash can switch thinking off
        elif "2.5" in model:
            # 2.5 Pro cannot switch thinking off: cap it and leave room for the answer.
            config["thinkingConfig"] = {"thinkingBudget": THINKING_ALLOWANCE}
            config["maxOutputTokens"] = max_tokens + THINKING_ALLOWANCE
        elif not re.search(r"gemini-(1\.|2\.0)", model):
            # Newer or alias models ("gemini-3-...", "gemini-flash-latest") may think too and
            # take different settings: only leave extra room so the answer is not cut off.
            config["maxOutputTokens"] = max_tokens + 2 * THINKING_ALLOWANCE
        return config

    def complete(self, system: str, user: str, temperature: float, max_tokens: int) -> str:
        data = self._post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
            {"x-goog-api-key": self.api_key},
            {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": self.generation_config(temperature, max_tokens),
            },
        )
        candidates = data.get("candidates") if isinstance(data, dict) else None
        candidate = candidates[0] if isinstance(candidates, list) and candidates else None
        if not isinstance(candidate, dict):
            feedback = data.get("promptFeedback") if isinstance(data, dict) else None
            blocked = feedback.get("blockReason") if isinstance(feedback, dict) else None
            if blocked:
                raise ProviderError(f"gemini: request blocked ({blocked})", False)
            raise ProviderError("gemini: malformed or blocked response", True)
        content = candidate.get("content")
        parts = content.get("parts") if isinstance(content, dict) else None
        parts = parts if isinstance(parts, list) else []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
        if candidate.get("finishReason") == "MAX_TOKENS":
            # Retrying the same prompt gives the same cut-off answer: let the router move on.
            raise ProviderError("gemini: answer was cut off (output token limit)", False)
        if not text.strip():
            raise ProviderError(
                f"gemini: empty answer ({candidate.get('finishReason') or 'no reason given'})", True
            )
        return text


class AnthropicProvider(_HTTPProvider):
    name = "anthropic"

    def __init__(self, api_key: str, model: str, **kw) -> None:
        super().__init__(**kw)
        self.api_key, self.model = api_key, model

    def complete(self, system: str, user: str, temperature: float, max_tokens: int) -> str:
        data = self._post(
            "https://api.anthropic.com/v1/messages",
            {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
            {
                "model": self.model,
                "max_tokens": max_tokens,
                "system": system,
                "messages": [{"role": "user", "content": user}],
            },
        )
        try:
            return "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")
        except (KeyError, TypeError) as exc:
            raise ProviderError("anthropic: malformed response", True) from exc


def build_providers(
    settings: Settings, *, timeout: float | None = None, max_retries: int | None = None
) -> list[Provider]:
    """Providers in the configured order. timeout/max_retries override the settings
    (the router uses shorter values while the owner is waiting on screen)."""
    kw = {
        "timeout": settings.llm_timeout_seconds if timeout is None else timeout,
        "max_retries": settings.llm_max_retries if max_retries is None else max_retries,
    }
    available: dict[str, Provider] = {}
    if settings.groq_api_key:
        available["groq"] = OpenAICompatibleProvider(
            "groq", "https://api.groq.com/openai/v1", settings.groq_api_key, settings.groq_model,
            **kw,
        )
    if settings.gemini_api_key:
        available["gemini"] = GeminiProvider(settings.gemini_api_key, settings.gemini_model, **kw)
    if settings.openai_api_key:
        available["openai"] = OpenAICompatibleProvider(
            "openai", "https://api.openai.com/v1", settings.openai_api_key, settings.openai_model,
            **kw,
        )
    if settings.anthropic_api_key:
        available["anthropic"] = AnthropicProvider(
            settings.anthropic_api_key, settings.anthropic_model, **kw
        )
    return [available[name] for name in settings.provider_order if name in available]
