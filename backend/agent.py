"""LLM client and chat logic."""

import os

from openai import OpenAI


def get_client() -> OpenAI:
    return OpenAI(
        base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434") + "/v1",
        api_key="ollama",
    )


def chat(message: str) -> str:
    client = get_client()
    model = os.getenv("MODEL", "gemma3:4b")
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": message}],
    )
    return response.choices[0].message.content
