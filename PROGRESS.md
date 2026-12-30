# Kora: Progress Log

The running record of how Kora is being built: where it stands, what was done, what went wrong, and why things are the way they are.

- **`AGENT.md`** describes how the project works *now*.
- **`PROGRESS.md`** (this file) records how it *got* here.

**Keeping it up to date:** at the end of a work session, update the stage table, add an entry at the top of the work log, and record any problem that took real effort to solve. Templates are at the bottom.

## Current status

_Last updated: 2026-12-30_

| Stage | Goal | Status |
|---|---|---|
| 1. Foundation | API, login, local and cloud chat, basic OS actions, tests, CI | 🟡 Nearly done |
| 2. Brain | LLM picks and runs actions, conversation memory, system prompt | ⬜ Not started |
| 3. Safety | Approval before powerful actions, structured logging | ⬜ Not started |
| 4. Interface | Desktop or web client, streaming replies | ⬜ Not started |
| 5. Abilities | Write and search files, reminders, clipboard, web search, voice | ⬜ Not started |
| 6. Packaging | Installer, start with Windows, settings screen | ⬜ Not started |

### Next steps

- [ ] Set a real `API_KEY` in `.env` (example values are now refused)
- [ ] Push and confirm CI passes on both Ubuntu and Windows
- [ ] Try one real chat with Ollama and one with the cloud fallback (tests use simulated models)
- [ ] Test whether the local model can call tools reliably; choose another if not
- [ ] Plan stages 2 and 3 together, so approval exists before the LLM can act

## Work log

Newest first.

### 2026-12-30: Progress log

- Added this file.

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
| 2026-12-29 | Write shell commands in Python | Removes the gap between what is checked and what runs |
| 2026-12-29 | `open_app` uses an allow-list | Safer to list what is allowed than guess what is dangerous |
| 2026-12-29 | A slow model never triggers the cloud fallback | Keeps private messages on the computer |
| 2026-12-27 | One SDK (`openai`) for Ollama and cloud | Switching provider is only a `.env` change |
| 2026-12-26 | Mock outside programs and models in tests | Tests run anywhere, without Ollama |

## Templates

Copy these when adding an entry. Never paste API keys or other secrets here.

```markdown
### YYYY-MM-DD: Short title

- What was done (`commit`)
- Result

### Problem in a few words (YYYY-MM-DD)

- **What happened:**
- **Why:**
- **Solution:**
- **Lesson:**
```
