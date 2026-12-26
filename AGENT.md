# AI Assistant

This repository contains a local desktop assistant with a FastAPI backend.

## Project structure

```
ai-assistant/
├── .env                  — local configuration and API keys (never commit)
├── requirements.txt      — Python dependencies
├── backend/
│   ├── main.py           — FastAPI app init, mounts router
│   ├── models.py         — Pydantic request/response schemas
│   ├── agent.py          — LLM client and chat logic (Ollama)
│   ├── tools.py          — OS tools: open app, read file, run shell
│   └── routes.py         — HTTP endpoint definitions
└── tests/
    └── test_tools.py     — basic tool tests
```

## Setup

From the repository root (Windows):

```cmd
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Run the backend

```cmd
uvicorn backend.main:app --reload
```

The API is available at `http://127.0.0.1:8000`.

## Run tests

```cmd
pip install pytest
pytest tests/
```

## Configuration

`.env` controls which model is used:

```
MODEL=gemma3:4b
OLLAMA_BASE_URL=http://localhost:11434
```

Ollama must be running locally with the model pulled:

```cmd
ollama pull gemma3:4b
ollama serve
```

## Example requests

```bash
curl http://127.0.0.1:8000/health

curl -X POST http://127.0.0.1:8000/chat \
  -H "Content-Type: application/json" \
  -d "{\"message\": \"Hello, who are you?\"}"

curl -X POST http://127.0.0.1:8000/chat \
  -H "Content-Type: application/json" \
  -d "{\"message\": \"Read this file\", \"action\": \"read_file\", \"argument\": \"./notes.txt\"}"
```

## Tasks

- [x] Connect `/chat` to AI model using configuration from `.env` (Ollama, gemma3:4b).
- [x] Restructure project: separate models, agent, routes, and tools.
- [x] Add basic tests for tools.
- [ ] Add request authentication before allowing non-localhost access.
- [ ] Add an explicit approval flow for powerful OS actions.
- [ ] Replace unrestricted shell execution with a safe command allow-list.
- [ ] Expand test coverage to `/health`, `/chat`, and agent.
- [ ] Add structured logging and error handling.
- [ ] Add a simple desktop or web client.
- [ ] Add streaming responses for long-running assistant replies.

## Safety

Keep the server bound to localhost while shell execution is available. Treat all
action arguments as untrusted input. Do not expose API keys, `.env`, or command
output containing secrets.
