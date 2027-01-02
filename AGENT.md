# AI Assistant

A local desktop AI assistant with a FastAPI backend. By default it runs entirely on-device using Ollama. When a local model is not available, it can use any OpenAI-compatible cloud API instead (see `LLM_PROVIDER`). The backend exposes a REST API that routes chat messages to a local LLM and handles OS actions (open apps, read files, run shell commands).

There are two ways to run an action. A client can name one directly with `action`, which skips the LLM. Or the user can ask in plain words, and the local LLM requests the action. The LLM can list files, find files by name, and get the date and time straight away. Opening an app or saving a note always waits for the user's approval. It cannot read file contents; that is planned for later. Recent messages in the same chat are remembered until the server restarts.

## Project structure

```
Kora/
├── .env                  — local config: LLM provider, models, keys (never commit)
├── .env.example          — template for .env
├── DESIGN.md             — the goal, the rules to keep, and what is planned
├── PROGRESS.md           — progress log: status, history, problems faced, decisions
├── requirements.txt      — Python dependencies (fastapi, uvicorn, pydantic, openai, python-dotenv)
├── backend/
│   ├── main.py           — FastAPI app init, loads .env, mounts router
│   ├── models.py         — Pydantic schemas: ChatRequest, ChatResponse, Approval
│   ├── agent.py          — prompts, the tool loop, and the local-to-cloud fallback (async)
│   ├── llm/              — talking to models
│   │   ├── base.py       — what every model looks like to Kora, and Kora's own error types
│   │   ├── providers.py  — reads .env and decides which models to try
│   │   └── openai_compatible.py — Ollama and cloud APIs; the only file that uses the openai package
│   ├── static/           — chat window (index.html, app.js, style.css), served at /
│   ├── memory.py         — recent turns of each conversation (in memory)
│   ├── activity.py       — log of actions, in logs/activity.jsonl
│   ├── applog.py         — running log: starts, reply times, actions, errors, in logs/kora.log
│   ├── approvals.py      — actions waiting for the user's yes or no (in memory)
│   ├── auth.py           — API key auth: X-API-Key header, FastAPI dependency injection
│   ├── tools/            — every tool, each defined once
│   │   ├── registry.py   — what a tool is, its risk level, and the list of tools
│   │   ├── apps.py       — open_app (allow-list)
│   │   ├── files.py      — list_files, find_files, read_file (confined to FILES_ROOT)
│   │   ├── notes.py      — create_note (only adds files)
│   │   └── system.py     — get_date_time, and the shell commands written in Python
│   └── routes.py         — Endpoints: GET /health (open), POST /chat, /chat/stream, /approvals/{id} and GET /activity (auth required)
├── .github/
│   └── workflows/
│       └── ci.yml        — GitHub Actions: runs pytest on push/PR to main (Python 3.12, Ubuntu + Windows)
├── evals/
│   └── tool_calling.py   — checks which action a real Ollama model picks (manual, not in CI)
└── tests/
    ├── conftest.py       — keeps test entries out of the real logs
    ├── test_applog.py    — the running log, and what must not be in it
    ├── test_activity.py  — what is logged, and what must not be
    ├── test_actions.py   — LLM tool calls, approvals, conversation memory and streaming, mocked LLM
    ├── test_registry.py  — a new tool needs one definition; unsafe definitions are refused
    ├── test_tools.py     — app allow-list, injection rejection, path confinement
    ├── test_agent.py     — mocked OpenAI client, provider selection, local→cloud fallback, timeouts
    ├── test_llm.py       — stopping a reply, chats at the same time, provider errors
    ├── test_auth.py      — 401 no key, 403 wrong key, 200 valid key, 500 unconfigured or example key
    └── test_api.py       — all endpoints, all error paths (incl. 502/503/504 LLM errors), auth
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
ollama pull qwen3:4b
ollama serve
```

## Configuration

Copy `.env.example` to `.env` and fill it in. Example `.env`:

```
# Server auth
API_KEY=your-own-random-key

# Which LLM to use: ollama (default) | api | auto
LLM_PROVIDER=auto

# Seconds to wait for a reply, per attempt (default: 120)
LLM_TIMEOUT=120

# Local model (Ollama)
MODEL=qwen3:4b
OLLAMA_BASE_URL=http://localhost:11434

# Cloud model (any OpenAI-compatible API)
LLM_API_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=your-provider-key
LLM_API_MODEL=your-provider-model-name

# Folder that read_file and run_shell may touch (default: the server's working directory)
FILES_ROOT=~/Documents/kora-files

# Apps open_app may launch (default: a small built-in list)
ALLOWED_APPS=notepad,calc,code
```

Values in `.env` replace variables already set in the terminal. Restart the server after editing it.

- `API_KEY`: needed for the `/chat` endpoint. Requests without a valid `X-API-Key` header are rejected. This is Kora's own key, not the LLM provider's. The example values `change-me` and `dev-secret-key-change-me` are refused. Generate a key with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
- `LLM_PROVIDER`:
  - `ollama`: local model only.
  - `api`: cloud API only.
  - `auto`: try Ollama first. If Ollama is unreachable or the model isn't pulled, use the cloud API.
- `LLM_TIMEOUT`: seconds to wait for the model, per attempt. Raise it if a slow local model needs longer. Connecting is limited to 5 seconds.
- `MODEL` and `OLLAMA_BASE_URL`: the Ollama model name (pull it first) and the server address. For actions, use a model that supports tools, such as `qwen3:4b`. `gemma3:4b` does not, so it can only chat.
- `LLM_API_BASE_URL`, `LLM_API_KEY` and `LLM_API_MODEL`: the cloud provider settings. Any OpenAI-compatible endpoint works. The URL defaults to OpenAI. The key and model are required for `api` mode, and for `auto` mode to have a fallback.
- `FILES_ROOT`: the only folder `read_file` and `run_shell` may read or list.
- `LOG_DIR`: folder for both logs (default: `logs/` in the project, ignored by git).
- `ALLOWED_APPS`: comma-separated names `open_app` may launch, case-insensitive. It replaces the default list (`DEFAULT_ALLOWED_APPS` in `tools/apps.py`).

In `api` mode, and when `auto` falls back, chat messages leave the machine and go to the cloud provider. OS actions always run locally.

## Run the backend

```bash
uvicorn backend.main:app --reload
```

The API is available at `http://127.0.0.1:8000`. Open that address in a browser for the chat window. Interactive docs at `/docs`.

The chat window asks once for your `API_KEY` and keeps it in that browser's local storage. **Change key** removes it. When Kora wants to open an app or save a note, the window shows Yes and No buttons, and the full text of the note. Replies appear as they are written, and **Stop** ends one early. **Activity** shows what Kora did.

## Run tests

```bash
pip install pytest
pytest tests/ -m "not integration"
```

All tests pass on Windows. `test_read_file_symlink_escape_denied` is skipped there unless Developer Mode is on or the terminal is elevated, because Windows restricts creating symlinks.

CI runs automatically on push to `main` and on pull requests via GitHub Actions (Python 3.12 on Ubuntu and Windows).

## API endpoints

### GET /health
No auth required. Returns `{"status": "ok"}`.

### POST /chat
Requires `X-API-Key` header.

**Plain chat** (routed to LLM):
```bash
curl -X POST http://127.0.0.1:8000/chat \
  -H "Content-Type: application/json" \
  -H "X-API-Key: your-own-random-key" \
  -d "{\"message\": \"Hello, who are you?\"}"
```

**OS action** (open_app, read_file, shell):
```bash
curl -X POST http://127.0.0.1:8000/chat \
  -H "Content-Type: application/json" \
  -H "X-API-Key: your-own-random-key" \
  -d "{\"message\": \"Read this file\", \"action\": \"read_file\", \"argument\": \"./notes.txt\"}"
```

**Continuing a conversation**: each LLM reply includes a `conversation_id`. Send it with the next message and Kora remembers what came before. Without it, or if the server no longer knows it, a new conversation starts and the reply has a new id.

### POST /chat/stream
Requires `X-API-Key` header. Takes `message` and `conversation_id`, and sends the reply while it is being written, as one JSON object per line. The chat window uses this.

| `type` | Meaning |
|---|---|
| `status` | What Kora is doing, such as "Looking at your files…" |
| `text` | The next piece of the reply |
| `reset` | Discard the text so far; a new answer is starting |
| `done` | Always last on success. Same fields as a `/chat` response, with the full reply |
| `error` | Always last on failure, with `status` and `detail`. The HTTP status is still 200 |

Ignore blank lines. Closing the connection stops the model at once, even before the first word, and the unfinished exchange is not remembered.

### POST /approvals/{id}
Requires `X-API-Key` header. When the LLM wants to open an app or save a note, `/chat` does not do it. It returns an approval:

```json
{"reply": "Open calc?", "result": null, "approvals": [{"id": "...", "action": "open_app", "argument": "calc", "content": "", "yes_label": "Yes, open Calculator"}]}
```

For a note, `action` is `create_note`, `argument` is the file it will be saved as, and `content` is its text. `yes_label` is the text for the Yes button.

Send the user's decision with that id, using `true` to go ahead or `false` to refuse:

```bash
curl -X POST http://127.0.0.1:8000/approvals/THE_ID \
  -H "Content-Type: application/json" \
  -H "X-API-Key: your-own-random-key" \
  -d "{\"approve\": true}"
```

The response has `reply`, and `display_reply` with friendlier names for the chat window.

An approval works once and expires after 5 minutes. After that, the response is 404. Typing "yes" in the chat does not approve anything.

### GET /activity
Requires `X-API-Key` header. Returns the latest logged actions, newest first. `limit` is 1 to 500 (default 100).

```json
[{"time": "2026-12-30T18:52:19+05:30", "source": "assistant", "action": "open_app", "argument": "calc", "outcome": "done", "detail": "", "label": "Open Calculator"}]
```

- `source`: `assistant` if the LLM asked, `api` if a client named the action directly
- `outcome`: `asked`, `done`, `failed` or `refused`
- `detail`: the reason, if it failed
- `label`: a readable description, added when the log is read and not stored in it

### Shell commands

The `shell` action supports a fixed set of commands. They are implemented in Python and behave the same on every OS:

| Command | Accepts |
|---|---|
| `echo` | any text |
| `date`, `whoami`, `hostname`, `pwd` | no arguments |
| `cat`, `type` | one or more file paths |
| `ls`, `dir` | paths, plus `-a`, `-l`, `-1` (`dir` also takes `/a` and `/b`) |

A missing file gives a 200 response with `returncode` 1 and a message in `stderr`. Refused commands and paths give a 400. Quotes are not supported, so use `read_file` for paths containing spaces.

## Security

- **Authentication**: `/chat` requires a valid `X-API-Key` header. No key → 401. Wrong key → 403. Server key missing or still an example value → 500. `/health` is open.
- **Shell allow-list**: `run_shell` only permits: `echo`, `date`, `whoami`, `hostname`, `dir`, `ls`, `pwd`, `type`, `cat`. All other commands are rejected with a ValueError.
- **No shell**: `run_shell` never starts a process. Each command is a Python function, so no shell parses the input. It also rejects the characters ``& | ; < > ` $ ( ) { } ! " ' % ^ * ? [ ] ~`` and line breaks, because quoting, globbing and expansion are not supported.
- **File confinement**: `read_file`, plus the path arguments of `cat`, `type`, `ls` and `dir`, must resolve (symlinks followed) inside `FILES_ROOT`. `.env*` files and the `.git`, `.ssh`, `.aws`, `.gnupg` and `.venv` folders are always denied. Violations raise `PermissionError` (400). Relative paths start from `FILES_ROOT`.
- **Constant-time key check**: `auth.py` compares API keys with `secrets.compare_digest`.
- **App allow-list**: `open_app` only launches names in `ALLOWED_APPS` (or the default list). It also rejects shell metacharacters (`& | ; < > $ () {} ! " '`).
- **Notes only add files**: approved notes are saved as new `.txt` files in `FILES_ROOT/Notes`. Characters that could form a path are removed from the title, and an existing file is never overwritten; the new one gets a number instead.
- **File search**: only file names inside `FILES_ROOT` are searched, never contents. Hidden files and folders are skipped. A search stops after 20 results or about 5 seconds.
- **Approval for LLM actions**: the LLM cannot open an app or save a note itself. The approval comes from the client, never from text the model writes, and the app is checked against the allow-list again when approved. A direct `open_app` request from a client needs no extra approval.
- **No actions for the cloud**: only the local model gets tools, so file names are not sent to a cloud provider.
- **Local turns stay local**: messages answered by the local model are never sent to the cloud as history. In `auto` mode, the cloud model therefore does not know what was said to the local one.
- **Activity log**: every action is logged with its result, including blocked ones. Chat messages, replies, note text and file contents are not logged, but file names, app names and shell commands are. The log is kept on this computer and limited to two files of about 1 MB each. If it cannot be written, the action still runs.
- **Running log**: `logs/kora.log` is a text file with starts and stops, how long each reply took, stopped and failed replies, refused requests, actions, and server crashes. Kora does not write chat text, note text or keys to it, but an error message from a provider or a crash could quote some. It is limited to two files of about 1 MB each. "Kora stopped" is missing if the process was killed. If the file cannot be opened, Kora runs without it.
- **App verification**: On Windows, `open_app` uses `shutil.which()` to verify an app exists before launching. Missing apps and failed launches return 400.
- **Error handling**: `routes.py` maps tool errors (`OSError`, including `FileNotFoundError` and `PermissionError`, and `ValueError`) to 400. LLM failures return 503 (no provider reachable or configured), 502 (the provider returned an error) or 504 (the model took longer than `LLM_TIMEOUT`).
- Keep the server bound to localhost. Treat all action arguments as untrusted input. Do not expose `.env` or command output containing secrets.

## Security and reliability fixes (December 2026)

A review found the problems below. Each entry covers what was wrong, why it happened, and how it was fixed.

### 1. `shell` could read blocked files using a comma (Windows)

- **Problem**: `type a.txt,.env` printed `.env`, including its API keys. `type a.txt,..\outside.txt` read a file outside `FILES_ROOT`.
- **Cause**: two parsers disagreed. `safe_path` saw one harmless filename, `a.txt,.env`. The command then went to `cmd /c`, which treats a comma as a separator and opened two files.
- **Fix**: `run_shell` no longer starts any process. All nine commands are Python functions (now in `tools/system.py`), and the path that is checked is the path that is opened. Blocking the comma alone would have fixed this case but left `cmd`'s other parsing rules in play.

### 2. `shell` skipped the path check for arguments starting with `/` (Windows)

- **Problem**: `cat /c/Users/...` could read any file the server's account could, when Git's Unix tools were on the PATH.
- **Cause**: any argument starting with `/` was assumed to be a Windows flag such as `/b`, and flags were not checked.
- **Fix**: only the exact flags `/a` and `/b` are recognised, and only for `dir`. Everything else starting with `/` is a path and is checked. Unknown `-` options for `ls` and `dir` are rejected.

### 3. `date` and `hostname` arguments were not checked (Linux)

- **Problem**: GNU `date -f <file>` repeats lines of the file in its error messages, which could expose files outside `FILES_ROOT`. This was found by reading the code and was not reproduced.
- **Cause**: only `cat`, `type`, `ls` and `dir` had their arguments checked.
- **Fix**: `date`, `whoami`, `hostname` and `pwd` accept no arguments, and the real programs are no longer run.

### 4. `open_app` could launch any program

- **Problem**: any installed program could be started, including `powershell`.
- **Cause**: names were checked for unsafe characters, but not against a list of permitted apps.
- **Fix**: `open_app` only launches apps in `ALLOWED_APPS`, or a small default list if that is empty. Names are matched whole, so a path such as `C:\tools\notepad` is refused.

### 5. The server accepted the example API key

- **Problem**: the server ran normally with `API_KEY=change-me`, a value anyone can read in this repository.
- **Fix**: `/chat` returns 500 with an explanation while the key is an example value. `API_KEY` is now blank in `.env.example`.

### 6. A stalled model could hang a request for 10 minutes

- **Problem**: no timeout was set, so the OpenAI SDK's 10-minute default applied.
- **Fix**: `LLM_TIMEOUT` (default 120 seconds) limits each attempt, and a timeout returns 504. The cloud client retries up to twice, so a cloud request can take about three times as long.
- **Privacy detail**: the SDK reports a timeout as a type of connection error, so in `auto` mode a slow local model would have sent the message to the cloud. Now only a failure to connect, or a missing model, triggers the fallback.

### 7. Failed app launches were reported as success

- **Problem**: a missing app returned HTTP 200 with "Completed open_app". The error was only visible inside `result`.
- **Fix**: `open_app` raises an error and the API returns 400. On Windows, `launch_requested` still only means Windows was asked to start the app.

### 8. `read_file` loaded whole files into memory

- **Problem**: the entire file was read before being cut to 100,000 characters.
- **Fix**: it now reads only the characters it returns.

### 9. CI did not test Windows

- **Problem**: CI ran on Ubuntu only, so the Windows bugs above failed locally but never in CI.
- **Fix**: CI now runs on Ubuntu and Windows. The symlink test is skipped only where Windows refuses to create symlinks.

### Behaviour changes to know about

- If `.env` still has an example `API_KEY`, `/chat` stops working until you set your own.
- Apps outside the default list must be added to `ALLOWED_APPS`.
- `shell` output is plainer than the real commands, and options such as `ls -R` and `dir /s` are no longer available.

## Adding a tool

Write the function in a module in `backend/tools/`, then call `register(Tool(...))` below it. The agent, routes and chat window need no changes. A new module also needs an import in `backend/tools/__init__.py`.

- `risk` is required. `Risk.SAFE` runs straight away, so use it only for tools that look at things. `Risk.ASK` is for anything that opens, adds or changes something, and needs `ask=Ask(...)` with the approval texts.
- `ask.prepare` checks the request before the user sees it. `run` must check again, because things can change before the click.
- `main` is the parameter that may be logged. Never choose one that can hold private text.
- `for_model` offers the tool to the model. `direct` allows it as `action` in `POST /chat`, where no approval is asked. Both are off by default.

`tests/test_registry.py` has a complete example, and a list of the tools that need approval to update.

## Architecture decisions

- **One definition per tool**: shared code must not mention a particular tool, so adding one cannot miss a place. A test checks this.
- **Limited tool loop**: one message uses at most 3 model calls, and the last has no tools, so the model has to answer.
- **Short conversation memory**: Ollama often gives models only 4096 tokens of context, so `memory.py` keeps the newest 10 turns, up to 4,000 characters in total. Up to 50 conversations are kept. Nothing is written to disk.
- **The model learns each decision**: after Yes or No, the stored tool result is updated, so the model knows whether the app was really opened.
- **Stopping a reply must stop the model**: the agent and model client are async, so a disconnect cancels the request to the model wherever it is. `_ReplyStream` in `routes.py` makes Starlette listen for the disconnect and closes a reply that was cancelled between two lines. Wrap every async generator in `aclosing(...)`, or its cleanup may run late and the model keeps working.
- **Tools run in a thread**: a slow tool can't hold up other chats. A thread can't be cancelled, so a file search may run on for up to about 5 seconds after Stop, and its result is dropped.
- **Kora's own errors**: providers raise only `LLMError` and its subclasses, so the rest of the code doesn't depend on any SDK.
- **Approvals in memory**: simple, and a restart clears them. The server must run as a single process.
- **Shell commands in Python**: a check is only reliable if nothing re-interprets the input afterwards. To add a command, write a function, register it in `_COMMANDS` in `tools/system.py`, and pass every path through `safe_path`.
- **One SDK for local and cloud**: Ollama exposes an OpenAI-compatible API, so the `openai` package is the client for both Ollama and the cloud API. Switching between them is only a `.env` change. In `auto` mode, fallback happens only on a connection error or a missing model (404). Other errors, such as a bad prompt, a rate limit or a slow reply, are returned as they are and don't silently switch providers. The Ollama client has retries turned off so the fallback happens quickly.
- **FastAPI dependency injection for auth**: `require_api_key` is a reusable dependency — add it to any new route that needs protection.
- **Mocked tests everywhere**: All tests run without Ollama, without launching real apps, and on any OS. CI uses Ubuntu and Windows; local dev is Windows.
- **Allow-list over block-list**: Shell commands are allow-listed (not block-listed) because it's safer to enumerate what's safe than to guess what's dangerous.

## Tasks

### Completed
- [x] Connect `/chat` to AI model using configuration from `.env` (Ollama, gemma3:4b)
- [x] Restructure project: separate models, agent, routes, and tools
- [x] Set up GitHub Actions CI pipeline
- [x] Comprehensive test suite: 277 tests across tools, registry, agent, models, API, auth, and logs
- [x] Replace unrestricted shell execution with a safe command allow-list
- [x] Harden `open_app`: reject shell metacharacters, verify apps on Windows
- [x] Fix error handling: catch `TimeoutExpired`, `PermissionError`, `OSError` in routes
- [x] Remove dead code (`_is_macos`)
- [x] Add API key authentication for `/chat` endpoint
- [x] Fix `run_shell` injection (`echo hi; rm -rf ~` got past the allow-list)
- [x] Confine `read_file` and `run_shell` paths to `FILES_ROOT`; block `.env` and secret folders
- [x] Constant-time API key comparison
- [x] Cloud API support: `LLM_PROVIDER=ollama|api|auto` with local→cloud fallback
- [x] Replace `run_shell` processes with Python functions (fixes the Windows and Linux path bypasses)
- [x] Add an app allow-list, reject example API keys, add an LLM timeout
- [x] Run CI on Windows as well as Ubuntu
- [x] Let the local LLM open apps (with approval), list files and get the time
- [x] Add a system prompt
- [x] Add a simple web chat window with Yes/No approval buttons
- [x] Add conversation memory
- [x] Stream replies, with a Stop button
- [x] Add an activity log
- [x] Add a running log for errors, reply times and refused requests
- [x] Let the LLM save notes (with approval) and find files by name
- [x] Define each tool once, in a registry
- [x] Separate, async model layer; Stop cancels the model at once

### Remaining

The full plan and its order are in `DESIGN.md`.

- [ ] Remember conversations and facts after a restart
- [ ] Turn the web chat window into a desktop app
- [ ] Allow actions with a cloud model, once everything works locally (needs a decision on what may leave the computer)
- [ ] Read and analyse documents, using RAG (last, after the other stages)
