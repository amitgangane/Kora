"""Reads .env to decide which models to use, in which order.

LLM_PROVIDER is one of:

- "ollama" (default): local model only.
- "api": cloud API only.
- "auto": try Ollama first; if it is unreachable or the model is not
  pulled, fall back to the cloud API.
"""

import os

from backend.llm.base import LLMUnavailableError, Model, Provider
from backend.llm.openai_compatible import OpenAICompatibleModel

DEFAULT_TIMEOUT_SECONDS = 120.0

VALID_PROVIDERS = {"ollama", "api", "auto"}


def _timeout() -> float:
    """Per-attempt limit on waiting for the model (LLM_TIMEOUT, in seconds)."""
    raw = os.getenv("LLM_TIMEOUT") or DEFAULT_TIMEOUT_SECONDS
    try:
        seconds = float(raw)
    except ValueError:
        seconds = 0.0
    if not 0 < seconds < float("inf"):
        raise LLMUnavailableError(f"invalid LLM_TIMEOUT: {raw}. Use a number of seconds above 0")
    return seconds


def _ollama_provider() -> Provider:
    return Provider(
        name="ollama",
        base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/") + "/v1",
        api_key="ollama",
        model=os.getenv("MODEL", "gemma3:4b"),
        # Fail fast so "auto" mode can fall back without waiting on retries.
        max_retries=0,
        timeout=_timeout(),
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
        timeout=_timeout(),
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


def open_model(provider: Provider) -> Model:
    """Connect to a provider. Call close() on the result afterwards."""
    return OpenAICompatibleModel(provider)
