"""LLM client and chat logic.

Supports a local Ollama model and any OpenAI-compatible cloud API.
LLM_PROVIDER picks which one to use:

- "ollama" (default): local model only.
- "api": cloud API only.
- "auto": try Ollama first; if it is unreachable or the model is not
  pulled, fall back to the cloud API.
"""

import os
from dataclasses import dataclass

import httpx
from openai import APIConnectionError, APITimeoutError, NotFoundError, OpenAI

DEFAULT_TIMEOUT_SECONDS = 120.0
CONNECT_TIMEOUT_SECONDS = 5.0

VALID_PROVIDERS = {"ollama", "api", "auto"}


class LLMUnavailableError(RuntimeError):
    """No configured LLM provider could answer the request."""


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    api_key: str
    model: str
    max_retries: int = 2


def _ollama_provider() -> Provider:
    return Provider(
        name="ollama",
        base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/") + "/v1",
        api_key="ollama",
        model=os.getenv("MODEL", "gemma3:4b"),
        # Fail fast so "auto" mode can fall back without waiting on retries.
        max_retries=0,
    )


def _api_provider() -> Provider:
    api_key = os.getenv("LLM_API_KEY")
    model = os.getenv("LLM_API_MODEL")
    if not api_key or not model:
        raise LLMUnavailableError(
            "cloud API not configured: set LLM_API_KEY and LLM_API_MODEL"
        )
    return Provider(
        name="api",
        base_url=os.getenv("LLM_API_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
        api_key=api_key,
        model=model,
    )


def get_providers() -> list[Provider]:
    """Return the providers to try, in order."""
    mode = (os.getenv("LLM_PROVIDER") or "ollama").strip().lower()
    if mode not in VALID_PROVIDERS:
        raise LLMUnavailableError(
            f"invalid LLM_PROVIDER: {mode}. Use one of: {', '.join(sorted(VALID_PROVIDERS))}"
        )
    if mode == "ollama":
        return [_ollama_provider()]
    if mode == "api":
        return [_api_provider()]

    # auto: local first, cloud as fallback when it is configured.
    providers = [_ollama_provider()]
    try:
        providers.append(_api_provider())
    except LLMUnavailableError:
        pass
    return providers


def get_timeout() -> httpx.Timeout:
    """Per-attempt limit on waiting for the model (LLM_TIMEOUT, in seconds)."""
    raw = os.getenv("LLM_TIMEOUT") or DEFAULT_TIMEOUT_SECONDS
    try:
        seconds = float(raw)
    except ValueError:
        seconds = 0.0
    if not 0 < seconds < float("inf"):
        raise LLMUnavailableError(f"invalid LLM_TIMEOUT: {raw}. Use a number of seconds above 0")
    return httpx.Timeout(seconds, connect=min(seconds, CONNECT_TIMEOUT_SECONDS))


def get_client(provider: Provider) -> OpenAI:
    return OpenAI(
        base_url=provider.base_url,
        api_key=provider.api_key,
        max_retries=provider.max_retries,
        timeout=get_timeout(),
    )


def _complete(provider: Provider, message: str) -> str:
    client = get_client(provider)
    response = client.chat.completions.create(
        model=provider.model,
        messages=[{"role": "user", "content": message}],
    )
    return response.choices[0].message.content or ""


def chat(message: str) -> str:
    providers = get_providers()
    failures: list[str] = []

    for provider in providers:
        try:
            return _complete(provider, message)
        except (APIConnectionError, NotFoundError) as exc:
            # APITimeoutError is a connection error too. If we did connect, the
            # model is just slow: don't resend the message to another provider.
            if isinstance(exc, APITimeoutError) and not isinstance(
                exc.__cause__, httpx.ConnectTimeout
            ):
                raise
            # Unreachable server or missing model: try the next provider.
            failures.append(f"{provider.name}: {exc}")

    raise LLMUnavailableError("no LLM provider available (" + "; ".join(failures) + ")")
