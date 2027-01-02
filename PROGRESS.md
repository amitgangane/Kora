# Kora: Progress Log

The running record of how Kora is being built: where it stands, what was done, what went wrong, and why things are the way they are.

- **`DESIGN.md`** describes where Kora is going, and the order of work.
- **`AGENT.md`** describes how the project works *now*.
- **`PROGRESS.md`** (this file) records how it *got* here.

**Keeping it up to date:** after every commit, add it to the commit history and the work log, update the stage table and next steps, and record any problem or decision. If the commit changes how Kora works, update `AGENT.md` too. Templates are at the bottom.

## Current status

_Last updated: 2027-01-02_

| Stage | Goal | Status |
|---|---|---|
| 1. Foundation | API, login, local and cloud chat, basic OS actions, tests, CI | ✅ Done |
| 2. Brain | LLM picks and runs actions, conversation memory, system prompt | ✅ Done |
| 3. Safety | Approval before powerful actions, structured logging | ✅ Done |
| 4. Interface | Desktop or web client, streaming replies | 🟡 Web chat window and streaming done, desktop app next |
| 5. Abilities | Notes, file search, reminders, clipboard, web search, voice | 🟡 Notes and file search done |
| 6. Packaging | Installer, start with Windows, settings screen | ⬜ Not started |
| 7. Documents | Read and analyse documents with RAG | ⬜ Planned last |

### Next steps

- [x] Set a real `API_KEY` in `.env` (example values are now refused)
- [x] Push and confirm CI passes on both Ubuntu and Windows
- [x] Try one real chat with Ollama
- [x] Test how reliably `qwen3:4b` calls tools (Ollama lists `gemma3:4b` as not supporting them)
- [x] Let the LLM request actions, with approval before it opens an app
- [x] Add a system prompt
- [x] Set `MODEL=qwen3:4b` in `.env` (`gemma3:4b` can only chat)
- [x] Add conversation memory
- [x] Define each tool once, in a registry (change 1 in `DESIGN.md`)
- [x] Try a real chat with the registry
- [x] Make the model layer async and cancellable (change 2 in `DESIGN.md`)
- [ ] Voice: first measure the speed of speech and language models (change 3 in `DESIGN.md`)
- [ ] Tell the model that text in files and tool results is not an instruction
- [ ] Decide whether Kora should remember things after a restart
- [x] Add an activity log
- [x] Add a running log for errors and slow replies
- [x] Add tools to save notes and find files
- [ ] Add reminders and clipboard tools
- [ ] Turn the chat window into a desktop app
- [ ] After all tools work locally: switch to a smarter cloud model with a real API key. Decide first which actions and data it may use, then rerun `evals/tool_calling.py` against it (the script needs a small change for that)

## Commit history

Newest first. Commits that only update documentation are not listed. For anything older, run `git log`.

| Commit | Date | Branch | What changed |
|---|---|---|---|
| `801bf9a` | 2027-01-02 | `feature/async-llm` | Model code moved to `backend/llm/` and made async; Stop cancels the model at once |
| `3488698` | 2027-01-02 | `main` | Merged pull request #3 into `main` |
| `55b12fd` | 2027-01-02 | `feature/tool-registry` | Each tool is defined once, in `backend/tools/`; added `DESIGN.md` |
| `24f06a1` | 2027-01-01 | `main` | Merged pull request #2 into `main` |
| `2a1b5ab` | 2026-12-30 | `feature/tool-calling` | Save notes, find files by name, and a running log (`logs/kora.log`) |
| `3a2e9e2` | 2026-12-30 | `feature/tool-calling` | Activity log and Activity button |
| `242b4a5` | 2026-12-30 | `feature/tool-calling` | Replies appear as they are written, with a Stop button |
| `243ffc7` | 2026-12-30 | `feature/tool-calling` | Conversation memory and New chat button |
| `55ea820` | 2026-12-30 | `feature/tool-calling` | Kora can open apps after approval; chat window with Yes and No buttons |
| `ea0d5c6` | 2026-12-30 | `main` | Merged pull request #1 into `main` |
| `52a91e9` | 2026-12-30 | `main` | `.env` takes priority over terminal variables |
| `eefe386` | 2026-12-30 | `main` | Fixed the shell file access bypass; added the app allow-list and LLM timeout |

## Work log

Newest first.

### 2027-01-02: Async model layer

- Merged pull request #3 (`3488698`) and protected `main` on GitHub: changes need a pull request with passing tests.
- Moved the model code out of `agent.py` into `backend/llm/` and made it async (`801bf9a`).
- Measured with `qwen3:4b`, three runs each, pressing Stop after 0.4 seconds: the request to the model ended after about 3 seconds before, and 0.4 now.
- The model's first response to a short message came after 2.3 seconds before, and 0.5 now (see the `localhost` problem below).
- Result on Windows: 276 tests passed, 1 skipped. Also checked the chat window in a real browser with a stand-in model, including Stop.

### 2027-01-02: Design document and tool registry

- Added `DESIGN.md` with the goal, the rules to keep and the order of work.
- Split `tools.py` into the `backend/tools/` package and defined each tool once (`55b12fd`). Before this, one tool was spread over four files. The safety checks were moved unchanged.
- The prompts and tool list sent to the model are identical to before.
- Result on Windows: 258 tests passed, 1 skipped. Also checked the chat window in a real browser with a stand-in model.
- Tried by hand with the real model: telling the time, opening Calculator and saving a note all worked, and all three appeared in Activity.

### 2027-01-01: Tool calling merged

- Merged pull request #2 (`24f06a1`). CI passed on Ubuntu and Windows.

### 2026-12-30: Progress log and first real chat

- Added this file.
- Ran the first real chat with Ollama and `gemma3:4b`. Login, file reading, `ls` and the blocked cases also worked on the live server.
- Made `.env` take priority over variables already set in the terminal.
- Merged pull request #1. CI passed on Ubuntu and Windows, which completes stage 1.
- Tested tool calling with `evals/tool_calling.py`. `qwen3:4b` with thinking on chose correctly in 24 of 24 requests (one run each): median 4.2 seconds, slowest 20.2. No action was executed.
- Kora now understands requests such as "open Calculator". It asks first, and opens the app only after approval through `/approvals/{id}`. Listing files and telling the time need no approval.
- Reran the test with Kora's real prompt and actions: 23 of 23 correct, median 4.3 seconds, slowest 24.9. Requests that need two model calls took 15 to 26 seconds.
- Added a chat window at `http://127.0.0.1:8000/` with Yes and No buttons, because copying approval ids from `/docs` was awkward and error-prone.
- Added conversation memory and a New chat button. In a live chat, `qwen3:4b` recalled a name from seven messages earlier and knew which app had been approved and which refused. This completes stage 2.
- Replies now stream into the chat window, with a Stop button. In one test, a reply of about 100 words started after 7.9 seconds and finished after 9.9; the first wait is the model thinking.
- Added an activity log and an Activity button in the chat window. This completes stage 3.
- Set `FILES_ROOT` to a separate `Documents/Kora` folder, so Kora no longer works inside its own code.
- Added two tools: save a note (with approval) and find files by name. `qwen3:4b` chose correctly in 29 of 29 requests (one run each): median 4.5 seconds, slowest 15.7.
- Added a running log, `logs/kora.log`, for errors, reply times, refused requests and crashes. Before this, errors were only shown in the terminal and lost when it closed.
- Committed the notes, file search and running log together (`2a1b5ab`), with 240 tests passing and 1 skipped (it needs a Windows permission).

### 2026-12-29: Security and reliability fixes

- Reviewed the project and found nine problems. All are fixed; `AGENT.md` explains each one.
- Rewrote the `shell` commands as Python functions, so no outside program runs.
- Added `ALLOWED_APPS` and `LLM_TIMEOUT`, and made the server refuse example API keys.
- Added Windows to CI.
- Result on Windows: 137 tests passed, 1 skipped.

### 2026-12-27: Login, file limits and cloud models

- Added API key login for `/chat` (`ffadb09`).
- Closed a shell injection hole, limited file access to `FILES_ROOT`, and added cloud LLM support with fallback (`08f3714`).

### 2026-12-26: Project started

- First version: FastAPI backend, Ollama chat, and three OS actions (`33cb0c1`).
- Added GitHub Actions CI (`2f047ee`) and a wider test suite (`a9a07b5`).
- Made the `open_app` tests work on any OS (`088b677`, `1696123`).
- Limited shell commands to an allow-list and fixed uncaught errors (`3360a0f`).

## Problems we faced

Newest first.

### Every message lost 2 seconds connecting to Ollama (2027-01-02)

- **What happened:** replies started about 2 seconds sooner after the move to async, which was not expected.
- **Why:** connecting to `localhost` took 2.2 seconds with the old client, but 0.15 with `127.0.0.1`. Most likely Windows tried the IPv6 address first, where Ollama was not listening. The async client tries the next address sooner, and needs about 0.3 seconds.
- **Solution:** none needed after the change. Setting `OLLAMA_BASE_URL=http://127.0.0.1:11434` would also save the last 0.3 seconds.
- **Lesson:** find out why something got faster, not only why it got slower.

### No logs appeared, although logging was built (2026-12-30)

- **What happened:** there was no `logs` folder, and `/activity` returned 404.
- **Why:** the running server had been started before the activity log was added. Python keeps using the code it loaded at the start.
- **Solution:** restart the server after every code or `.env` change, then refresh the chat window.
- **Lesson:** if a new feature seems missing, restart first.

### Stop didn't really stop the model (2026-12-30)

- **What happened:** after stopping a long reply, the next message took 46 seconds.
- **Why:** the web framework left the reply generator open when the browser disconnected, so Ollama kept writing in the background.
- **Solution:** the server now closes the model's stream on disconnect. The next message took about 7 seconds.
- **Lesson:** test cancelling with the real model. The mocked tests all passed with this bug present.

### Kora said it opened Calculator, but didn't (2026-12-30)

- **What happened:** "Open Calculator" got the reply "I've opened a calculator", but nothing opened. It also made up the time.
- **Why:** the server was still running code from before actions existed, and `MODEL` was `gemma3:4b`, which cannot use tools. It invented plausible answers.
- **Solution:** switched to `qwen3:4b`, restarted the server, and told chat-only models to say what they cannot do.
- **Lesson:** restart after code or `.env` changes, and don't trust a model's claim that it did something.

### The server kept using the old API key (2026-12-30)

- **What happened:** after a new `API_KEY` was saved in `.env`, the server still said it was the example value.
- **Why:** the VS Code terminal still held the old key, most likely loaded from `.env` when it opened (`python.terminal.useEnvFile`). `load_dotenv()` does not replace variables that already exist.
- **Solution:** `load_dotenv(override=True)` in `main.py`, so `.env` always wins.
- **Lesson:** when a setting seems ignored, check whether an environment variable is overriding the file.

### `shell` could still read protected files on Windows (2026-12-29)

- **What happened:** `type a.txt,.env` printed the secrets in `.env`, and `cat /c/Users/...` read files outside `FILES_ROOT`.
- **Why:** our check and Windows' `cmd` read the same text differently. We saw one filename; `cmd` saw two. Arguments starting with `/` were assumed to be flags and not checked.
- **Solution:** stopped using `cmd` and wrote the commands in Python.
- **Lesson:** a safety check only counts if nothing re-interprets the input after it.

### Tests failed on Windows but CI didn't show it (2026-12-29)

- **What happened:** three tests failed locally. CI could not catch them.
- **Why:** CI ran only on Ubuntu. Two failures were the real bug above. The third was Windows refusing to create a symlink without extra permission.
- **Solution:** fixed the bug, skipped the symlink test only where Windows refuses, and added Windows to CI.
- **Lesson:** test on the system the app is meant for.

### A slow local model could have sent chats to the cloud (2026-12-29)

- **What happened:** found while adding the timeout. In `auto` mode, a slow reply would have triggered the cloud fallback.
- **Why:** the OpenAI SDK treats a timeout as a kind of connection error.
- **Solution:** fall back only when Ollama can't be reached or the model is missing.
- **Lesson:** check what a library's error types include before acting on them.

### The command allow-list could be bypassed (2026-12-27)

- **What happened:** `echo hi; rm -rf ~` got past the allow-list.
- **Why:** only the first word was checked, and the shell ran the rest.
- **Solution:** rejected special shell characters and limited file paths to `FILES_ROOT`. This still left the Windows gap fixed on 2026-12-29.

### `open_app` tests depended on the computer running them (2026-12-26)

- **What happened:** the tests launched `notepad`, which doesn't exist on CI's Ubuntu machines.
- **Solution:** first chose an app per OS, then replaced real launches with mocks.
- **Lesson:** tests should not depend on what is installed.

## Decisions

| Date | Decision | Reason |
|---|---|---|
| 2027-01-02 | Test Stop over a real local connection, not only with mocks | Mocks passed while the model kept running (2026-12-30) |
| 2027-01-02 | A tool's risk level has no default | Forgetting it is an error, so no tool skips approval by accident |
| 2027-01-02 | List tool modules by hand in `tools/__init__.py` | Shows exactly which tools are active, unlike automatic discovery |
| 2026-12-30 | Notes can only be added, never changed or overwritten | A mistake by the model cannot destroy anything |
| 2026-12-30 | Log actions, but never chat text or file contents | Shows what Kora did without keeping private conversations |
| 2026-12-30 | Build and test everything with local models, then move to a smarter cloud model | Development stays free and private |
| 2026-12-30 | Memory is short and lost on restart | The local model has little room, and nothing private is saved to disk |
| 2026-12-30 | Build document reading last, as its own stage | It needs RAG to handle large or many documents, so the LLM has no file-reading action until then |
| 2026-12-30 | The LLM must get approval to open an app | A model can misunderstand, so the user has the final say |
| 2026-12-30 | Only the local model gets actions | Keeps file names off cloud servers |
| 2026-12-30 | Use `qwen3:4b`, with thinking on, for tool calling | 24 of 24 correct, and it runs locally. With thinking off, its reasoning leaked into the reply |
| 2026-12-29 | Write shell commands in Python | Removes the gap between what is checked and what runs |
| 2026-12-29 | `open_app` uses an allow-list | Safer to list what is allowed than guess what is dangerous |
| 2026-12-29 | A slow model never triggers the cloud fallback | Keeps private messages on the computer |
| 2026-12-27 | One SDK (`openai`) for Ollama and cloud | Switching provider is only a `.env` change |
| 2026-12-26 | Mock outside programs and models in tests | Tests run anywhere, without Ollama |

## Templates

Copy these when adding an entry. Never paste API keys or other secrets here.

```markdown
| `commit` | YYYY-MM-DD | `branch` | What changed |

### YYYY-MM-DD: Short title

- What was done (`commit`)
- Result

### Problem in a few words (YYYY-MM-DD)

- **What happened:**
- **Why:**
- **Solution:**
- **Lesson:**
```
