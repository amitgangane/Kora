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
│   ├── tools.py          — OS tools: open app, read file, run shell (allow-listed)
│   └── routes.py         — HTTP endpoint definitions with error handling
├── .github/
│   └── workflows/
│       └── ci.yml        — GitHub Actions CI pipeline
└── tests/
    ├── test_tools.py     — OS tool tests (mocked subprocess, cross-platform)
    ├── test_agent.py     — LLM agent tests (mocked OpenAI client)
    └── test_api.py       — FastAPI endpoint tests (TestClient)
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
pytest tests/ -m "not integration"
```

CI runs automatically on push to `main` and on pull requests via GitHub Actions.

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

## Security

- **Shell allow-list**: `run_shell` only permits: `echo`, `date`, `whoami`, `hostname`, `dir`, `ls`, `pwd`, `type`, `cat`. All other commands are rejected.
- **Input sanitization**: `open_app` rejects names containing shell metacharacters (`& | ; < > $ () {} ! " '`) to prevent command chaining (e.g. `notepad&calc`).
- **App verification**: On Windows, `open_app` uses `shutil.which()` to verify an app exists before launching. Missing apps return an error instead of a false `launch_requested`.
- **Error handling**: `routes.py` catches `TimeoutExpired` (504), `PermissionError` (400), and `OSError` (400) — no uncaught exceptions reach the client as 500s.
- Keep the server bound to localhost. Treat all action arguments as untrusted input. Do not expose API keys, `.env`, or command output containing secrets.

## Tasks

- [x] Connect `/chat` to AI model using configuration from `.env` (Ollama, gemma3:4b).
- [x] Restructure project: separate models, agent, routes, and tools.
- [x] Add basic tests for tools.
- [x] Set up GitHub Actions CI pipeline.
- [x] Expand test coverage: API endpoints, agent (mocked), tools with mocked subprocess.
- [x] Replace unrestricted shell execution with a safe command allow-list.
- [x] Harden `open_app`: reject shell metacharacters, verify apps on Windows.
- [x] Fix error handling: catch `TimeoutExpired`, `PermissionError`, `OSError` in routes.
- [x] Remove dead code (`_is_macos`).
- [ ] Add request authentication before allowing non-localhost access.
- [ ] Add an explicit approval flow for powerful OS actions.
- [ ] Add structured logging.
- [ ] Add a simple desktop or web client.
- [ ] Add streaming responses for long-running assistant replies.
