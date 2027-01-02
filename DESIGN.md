# Kora: Design

Where Kora is going, and the rules it must keep on the way.

- **`DESIGN.md`** (this file): the goal and the plan.
- **`AGENT.md`**: how the project works now.
- **`PROGRESS.md`**: what was done, and why.

Each part is marked **Exists today**, **Partly** or **Planned**. Update the marks when a change is finished.

## Goal

Kora is a desktop assistant for Windows that people can talk to live. It works with a model from any provider (cloud API or local), and the user chooses which. The model is a replaceable part; chat, tools, approvals and memory belong to Kora. In the end, anyone can install it with one installer, without Python, a terminal or a `.env` file.

Today Kora is a typed chat in the browser, started from a terminal and set up in `.env`.

## Flow

| Step | What happens | Status |
|---|---|---|
| 1. Input | Typed text or voice, turned into one common message format | **Partly**: typed text only |
| 2. Context | System prompt, recent chat, relevant facts and available tools | **Partly**: no facts |
| 3. Decide | The model answers, asks a question or requests a tool | **Exists today** (tools: local model only) |
| 4. Check | Ordinary code validates the request and its risk level | **Exists today** |
| 5. Approve | The user clicks Yes or No if the tool opens, adds or changes something | **Exists today** |
| 6. Act | Run the tool, log it, and return the result to the model, for a limited number of rounds | **Exists today** |
| 7. Output | One common event stream, shown as text, approval cards or speech | **Partly**: no speech |

## Target structure

Kora stays one program in one process: no microservices, Docker or database server. A folder is created only when a change needs it, with no empty placeholders.

| Path in `backend/` | Holds | Status |
|---|---|---|
| `main.py` | App start | **Exists today** |
| `api/` | Routes, auth, request and response models, voice WebSocket | **Planned**: now `routes.py`, `auth.py` and `models.py`; no WebSocket |
| `core/` | Async agent loop, prompts, approvals, conversation memory | **Planned**: now `agent.py` (async), `approvals.py` and `memory.py` |
| `llm/` | Common interface, OpenAI-compatible adapter, Anthropic adapter | **Partly**: no Anthropic adapter yet |
| `tools/` | `registry.py`, `apps.py`, `files.py`, `notes.py`, and `system.py` for the time and the built-in commands | **Exists today** |
| `voice/` | Speech detection, speech-to-text, text-to-speech, session | **Planned** |
| `storage/` | SQLite: conversations, messages, facts, settings | **Planned**, partly undecided (see below) |
| `secrets.py` | Provider keys in Windows Credential Manager | **Planned**: now in `.env` |
| `logs/` | Activity log, running log | **Planned**: now `activity.py` and `applog.py` |
| `static/` | Chat window | **Exists today** |

Before creating `backend/logs/`, change `logs/` to `/logs/` in `.gitignore`. Otherwise Git ignores the new code too.

## Rules that must stay true

The code enforces these today, with one exception: nothing yet tells the model that text in tool results is not an instruction. The approval step limits the harm until then.

- The model only requests actions. Code decides what is allowed, and the risk level of a tool is set in code, never by the model.
- Opening an app or saving a note needs a click. Typed or spoken "yes" does not count.
- Keep the protections in `backend/tools/`: `safe_path`, `FILES_ROOT`, the app allow-list, no real shell, and never overwriting notes.
- Text from files, web pages or tool results is information, not instructions.
- Never log chat text, note text, file contents or keys.
- Never commit `.env` or print its secrets.

## Planned rule changes

Each is made only in the change that needs it. Until then, the current rule applies.

| Planned | Today |
|---|---|
| Cloud models may use tools, but file access is off for each provider until the user allows it | Cloud models get no tools |
| Ask the user before switching from a local model to the cloud | In `auto` mode, Kora switches without asking |

**Not decided:** saving chats and facts on disk. Ask the project owner before building it. Today both are forgotten on restart.

## Voice design

**Planned.** Nothing here is built.

- Microphone → speech detection → speech-to-text → any model → sentence splitter → text-to-speech → speaker, over a WebSocket.
- Speaking over Kora stops playback, queued speech and the model. Kora remembers only what it actually said aloud. Actions that already ran are not undone.
- Speech-to-text and text-to-speech are replaceable, with local and cloud options.
- Target: about 1.8 seconds from when the user stops talking to when Kora speaks. This is a goal, not a measurement. `qwen3:4b` with thinking took 7.9 seconds just to start a reply; about 2 of those were a slow connection, since fixed.

## Order of work

One branch per change.

| Change | Status |
|---|---|
| 1. Tool registry. Same behaviour | **Exists today** |
| 2. Async, cancellable model layer, split out of `agent.py`. Same behaviour | **Exists today** |
| 3. Voice: push to talk, spoken replies, hands-free, interrupting. Measure the speed of speech and language models before choosing them | **Planned** |
| 4. Several providers, a model menu, and tools for cloud models | **Planned** |
| 5. Settings screen and secure key storage | **Planned** |
| 6. SQLite storage | **Planned** |
| 7. Desktop window, first-run setup and installer | **Planned** |

Later: reminders and alerts, web search, document reading (RAG).
