# AI Assistant

A local desktop AI assistant with a FastAPI backend. By default it runs entirely on-device using Ollama. When a local model is not available, it can use any OpenAI-compatible cloud API instead (see `LLM_PROVIDER`). The backend exposes a REST API that routes chat messages to a local LLM and handles OS actions (open apps, read files, run shell commands).

## Project structure

```
Kora/
├── .env                  — local config: LLM provider, models, keys (never commit)
├── requirements.txt      — Python dependencies (fastapi, uvicorn, pydantic, openai, python-dotenv)
├── backend/
│   ├── main.py           — FastAPI app init, loads .env, mounts router
│   ├── models.py         — Pydantic schemas: ChatRequest, ChatResponse
│   ├── agent.py          — LLM client: Ollama, cloud API, or auto fallback (OpenAI SDK)
│   ├── auth.py           — API key auth: X-API-Key header, FastAPI dependency injection
│   ├── tools.py          — OS tools: open_app (sanitized), read_file + run_shell (confined to FILES_ROOT)
│   └── routes.py         — Endpoints: GET /health (open), POST /chat (auth required)
├── .github/
│   └── workflows/
│       └── ci.yml        — GitHub Actions: runs pytest on push/PR to main (Python 3.12)
└── tests/
    ├── test_tools.py     — mocked subprocess, injection rejection, path confinement
    ├── test_agent.py     — mocked OpenAI client, provider selection, local→cloud fallback
    ├── test_auth.py      — 401 no key, 403 wrong key, 200 valid key, 500 unconfigured
    └── test_api.py       — all endpoints, all error paths (incl. 502/503 LLM errors), auth
```

## Setup

From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate      # macOS / Linux
# .venv\Scripts\activate       # Windows
pip install -r requirements.txt
```

For local mode, Ollama must be running with the model pulled:

```cmd
ollama pull gemma3:4b
ollama serve
```

## Configuration

Example `.env`:

```
# Server auth
API_KEY=dev-secret-key-change-me

# Which LLM to use: ollama (default) | api | auto
LLM_PROVIDER=auto

# Local model (Ollama)
MODEL=gemma3:4b
OLLAMA_BASE_URL=http://localhost:11434

# Cloud model (any OpenAI-compatible API)
LLM_API_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=your-provider-key
LLM_API_MODEL=your-provider-model-name

# Folder that read_file and run_shell may touch (default: the server's working directory)
FILES_ROOT=~/Documents/kora-files
```

- `API_KEY`: needed for the `/chat` endpoint. Requests without a valid `X-API-Key` header are rejected. This is Kora's own key, not the LLM provider's.
- `LLM_PROVIDER`:
  - `ollama`: local model only.
  - `api`: cloud API only.
  - `auto`: try Ollama first. If Ollama is unreachable or the model isn't pulled, use the cloud API.
- `MODEL` and `OLLAMA_BASE_URL`: the Ollama model name (pull it first) and the server address.
- `LLM_API_BASE_URL`, `LLM_API_KEY` and `LLM_API_MODEL`: the cloud provider settings. Any OpenAI-compatible endpoint works. The URL defaults to OpenAI. The key and model are required for `api` mode, and for `auto` mode to have a fallback.
- `FILES_ROOT`: the only folder `read_file` and `run_shell` may read or list.

In `api` mode, and when `auto` falls back, chat messages leave the machine and go to the cloud provider. OS actions always run locally.

## Run the backend

```bash
uvicorn backend.main:app --reload
```

The API is available at `http://127.0.0.1:8000`. Interactive docs at `/docs`.

## Run tests

```bash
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
- **No shell injection**: `run_shell` rejects the characters ``& | ; < > ` $ ( ) { } ! " ' % ^ * ? [ ] ~`` and line breaks, so only one command can run. On macOS/Linux it runs without a shell (`shell=False`). On Windows it goes through `cmd /c`, because `dir`, `type`, `echo` and `date` are cmd built-ins. That is safe because every cmd metacharacter is already rejected.
- **File confinement**: `read_file`, plus the path arguments of `cat`, `type`, `ls` and `dir`, must resolve (symlinks followed) inside `FILES_ROOT`. `.env*` files and the `.git`, `.ssh`, `.aws`, `.gnupg` and `.venv` folders are always denied. Violations raise `PermissionError` (400). `run_shell` runs with `FILES_ROOT` as its working directory.
- **Constant-time key check**: `auth.py` compares API keys with `secrets.compare_digest`.
- **Input sanitization**: `open_app` rejects names containing shell metacharacters (`& | ; < > $ () {} ! " '`) to prevent command chaining.
- **App verification**: On Windows, `open_app` uses `shutil.which()` to verify an app exists before launching. Missing apps return `error` status.
- **Error handling**: `routes.py` catches `TimeoutExpired` (504), `PermissionError` (400), `OSError` (400), `ValueError` (400), `FileNotFoundError` (400). LLM failures return 503 (no provider reachable or configured) or 502 (the provider returned an error). No uncaught exceptions reach the client as 500s.
- Keep the server bound to localhost. Treat all action arguments as untrusted input. Do not expose `.env` or command output containing secrets.

## Architecture decisions

- **One SDK for local and cloud**: Ollama exposes an OpenAI-compatible API, so the `openai` package is the client for both Ollama and the cloud API. Switching between them is only a `.env` change. In `auto` mode, fallback happens only on a connection error or a missing model (404). Other errors, such as a bad prompt or a rate limit, are returned as they are and don't silently switch providers. The Ollama client has retries turned off so the fallback happens quickly.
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
- [x] Fix `run_shell` injection (`echo hi; rm -rf ~` got past the allow-list)
- [x] Confine `read_file`/`cat` to `FILES_ROOT`; block `.env` and secret folders
- [x] Constant-time API key comparison
- [x] Cloud API support: `LLM_PROVIDER=ollama|api|auto` with local→cloud fallback

### Remaining
- [ ] Add an explicit approval flow for powerful OS actions
- [ ] Add structured logging
- [ ] Add a simple desktop or web client
- [ ] Add streaming responses for long-running assistant replies
