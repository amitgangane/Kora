"""Ollama and any cloud API that speaks the OpenAI chat format.

The only file that uses the openai package.
"""

from collections.abc import AsyncGenerator, Iterator
from contextlib import contextmanager

import anyio
import httpx
from openai import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AsyncOpenAI,
    BadRequestError,
    NotFoundError,
)

from backend.llm.base import (
    Answer,
    LLMError,
    LLMTimeoutError,
    LLMUnreachableError,
    Piece,
    Provider,
    ToolCall,
    ToolsNotSupportedError,
)

CONNECT_TIMEOUT_SECONDS = 5.0
CLOSE_TIMEOUT_SECONDS = 2.0


def get_client(provider: Provider) -> AsyncOpenAI:
    return AsyncOpenAI(
        base_url=provider.base_url,
        api_key=provider.api_key,
        max_retries=provider.max_retries,
        timeout=httpx.Timeout(
            provider.timeout, connect=min(provider.timeout, CONNECT_TIMEOUT_SECONDS)
        ),
    )


@contextmanager
def _kora_errors() -> Iterator[None]:
    """Turn the SDK's errors into Kora's own."""
    try:
        yield
    except APITimeoutError as exc:
        # If we did connect, the model is just slow. Another provider must not
        # get the message then, so this is not "unreachable".
        if isinstance(exc.__cause__, httpx.ConnectTimeout):
            raise LLMUnreachableError(str(exc)) from exc
        raise LLMTimeoutError(str(exc)) from exc
    except (APIConnectionError, NotFoundError) as exc:
        raise LLMUnreachableError(str(exc)) from exc
    except BadRequestError as exc:
        if "does not support tools" in str(exc):
            raise ToolsNotSupportedError(str(exc)) from exc
        raise LLMError(str(exc)) from exc
    except APIError as exc:
        raise LLMError(str(exc)) from exc
    # The SDK only translates errors raised before the first chunk.
    except httpx.TimeoutException as exc:
        raise LLMTimeoutError("Request timed out.") from exc
    except httpx.HTTPError as exc:
        raise LLMUnreachableError("Connection error.") from exc


async def _close(resource) -> None:
    """Close a stream or client, even while the task is being cancelled.

    Without the shield, a cancelled task could not wait for the close, and the
    model might keep working.
    """
    with anyio.move_on_after(CLOSE_TIMEOUT_SECONDS, shield=True):
        await resource.close()


class OpenAICompatibleModel:
    def __init__(self, provider: Provider) -> None:
        self._model = provider.model
        self._client = get_client(provider)

    async def close(self) -> None:
        await _close(self._client)

    async def reply(
        self, messages: list[dict], tools: list[dict], stream: bool
    ) -> AsyncGenerator[Piece | Answer, None]:
        request = {"model": self._model, "messages": messages}
        if tools:
            request["tools"] = tools
        create = self._client.chat.completions.create

        with _kora_errors():
            if not stream:
                message = (await create(**request)).choices[0].message
                yield Answer(message.content or "", [
                    ToolCall(call.id, call.function.name, call.function.arguments)
                    for call in message.tool_calls or []
                ])
                return

            text: list[str] = []
            calls: list[dict] = []
            chunks = await create(stream=True, **request)
            try:
                async for chunk in chunks:
                    if not chunk.choices:
                        continue
                    delta = chunk.choices[0].delta
                    for part in delta.tool_calls or []:
                        # A new id starts a new call. Later parts have no id and add to it.
                        if part.id or not calls:
                            calls.append({"id": part.id or "", "name": "", "arguments": ""})
                        calls[-1]["name"] += part.function.name or ""
                        calls[-1]["arguments"] += part.function.arguments or ""
                    if delta.content:
                        text.append(delta.content)
                    yield Piece(delta.content or "")
            finally:
                # Also runs when the user stops the reply, so the model stops working.
                await _close(chunks)
            yield Answer("".join(text), [ToolCall(**call) for call in calls])
