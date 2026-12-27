# AI Assistant

A local desktop AI assistant with a FastAPI backend. Runs entirely on-device using Ollama — no cloud dependency. The backend exposes a REST API that routes chat messages to a local LLM and handles OS actions (open apps, read files, run shell commands).

## Project structure

```
ai-assistant/
├── .env                  — local config: model name, Ollama URL, API key (never commit)
├── requirements.txt      — Python dependencies (fastapi, uvicorn, pydantic, openai, python-dotenv)
├── backend/
│   ├── main.py           — FastAPI app init, loads .env, mounts router
│   ├── models.py         — Pydantic schemas: ChatRequest, ChatResponse
│   ├── agent.py          — LLM client: connects to Ollama via OpenAI-compatible API
│   ├── auth.py           — API key auth: X-API-Key header, FastAPI dependency injection
│   ├── tools.py          — OS tools: open_app (sanitized), read_file, run_shell (allow-listed)
│   └── routes.py         — Endpoints: GET /health (open), POST /chat (auth required)
├── .github/
│   └── workflows/
│       └── ci.yml        — GitHub Actions: runs pytest on push/PR to main (Python 3.12)
└── tests/
    ├── test_tools.py     — 20 tests: mocked subprocess, cross-platform, metachar rejection
    ├── test_agent.py     — 3 tests: mocked OpenAI client, model env override
    ├── test_auth.py      — 5 tests: 401 no key, 403 wrong key, 200 valid key, 500 unconfigured
    └── test_api.py       — 14 tests: all endpoints, all error paths, auth included
```

## Setup

From the repository root (Windows):

```cmd
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Ollama must be running locally with the model pulled:

```cmd
ollama pull gemma3:4b
ollama serve
```

## Configuration

`.env` must contain:

```
MODEL=gemma3:4b
OLLAMA_BASE_URL=http://localhost:11434
API_KEY=dev-secret-key-change-me
```

- `MODEL` — Ollama model name (must be pulled first)
- `OLLAMA_BASE_URL` — Ollama server address
- `API_KEY` — required for `/chat` endpoint; requests without a valid `X-API-Key` header are rejected

## Run the backend

```cmd
uvicorn backend.main:app --reload
```

The API is available at `http://127.0.0.1:8000`. Interactive docs at `/docs`.

## Run tests

```cmd
pip install pytest
pytest tests/ -m "not integration"
```

CI runs automatically on push to `main` and on pull requests via GitHub Actions (Python 3.12 on Ubuntu).

## API endpoints

### GET /health
No auth required. Returns `{"status": "ok"}`.

### POST /chat
Requires `X-API-Key` header.

**Plain chat** (routed to LLM):
```bash
curl -X POST http://127.0.0.1:8000/chat \
  -H "Content-Type: application/json" \
  -H "X-API-Key: dev-secret-key-change-me" \
  -d "{\"message\": \"Hello, who are you?\"}"
```

**OS action** (open_app, read_file, shell):
```bash
curl -X POST http://127.0.0.1:8000/chat \
  -H "Content-Type: application/json" \
  -H "X-API-Key: dev-secret-key-change-me" \
  -d "{\"message\": \"Read this file\", \"action\": \"read_file\", \"argument\": \"./notes.txt\"}"
```

## Security

- **Authentication**: `/chat` requires a valid `X-API-Key` header. No key → 401. Wrong key → 403. Missing server config → 500. `/health` is open.
- **Shell allow-list**: `run_shell` only permits: `echo`, `date`, `whoami`, `hostname`, `dir`, `ls`, `pwd`, `type`, `cat`. All other commands are rejected with a ValueError.
- **Input sanitization**: `open_app` rejects names containing shell metacharacters (`& | ; < > $ () {} ! " '`) to prevent command chaining.
- **App verification**: On Windows, `open_app` uses `shutil.which()` to verify an app exists before launching. Missing apps return `error` status.
- **Error handling**: `routes.py` catches `TimeoutExpired` (504), `PermissionError` (400), `OSError` (400), `ValueError` (400), `FileNotFoundError` (400). No uncaught exceptions reach the client as 500s.
- Keep the server bound to localhost. Treat all action arguments as untrusted input. Do not expose `.env` or command output containing secrets.

## Architecture decisions

- **Ollama via OpenAI SDK**: Ollama exposes an OpenAI-compatible API, so we use the `openai` package as the client. This means swapping to a cloud model later only requires changing `.env` and `agent.py`.
- **FastAPI dependency injection for auth**: `require_api_key` is a reusable dependency — add it to any new route that needs protection.
- **Mocked tests everywhere**: All tests run without Ollama, without launching real apps, and on any OS. CI uses Ubuntu; local dev is Windows.
- **Allow-list over block-list**: Shell commands are allow-listed (not block-listed) because it's safer to enumerate what's safe than to guess what's dangerous.

## Tasks

### Completed
- [x] Connect `/chat` to AI model using configuration from `.env` (Ollama, gemma3:4b)
- [x] Restructure project: separate models, agent, routes, and tools
- [x] Set up GitHub Actions CI pipeline
- [x] Comprehensive test suite: 48 tests across tools, agent, API, and auth
- [x] Replace unrestricted shell execution with a safe command allow-list
- [x] Harden `open_app`: reject shell metacharacters, verify apps on Windows
- [x] Fix error handling: catch `TimeoutExpired`, `PermissionError`, `OSError` in routes
- [x] Remove dead code (`_is_macos`)
- [x] Add API key authentication for `/chat` endpoint

### Remaining
- [ ] Add an explicit approval flow for powerful OS actions
- [ ] Add structured logging
- [ ] Add a simple desktop or web client
- [ ] Add streaming responses for long-running assistant replies
