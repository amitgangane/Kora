"use strict";

const KEY = "kora-api-key";
const APP_NAMES = {
  calc: "Calculator", mspaint: "Paint", notepad: "Notepad", explorer: "File Explorer",
};
const appName = (app) => APP_NAMES[app.toLowerCase()] ?? app;
const $ = (id) => document.getElementById(id);
const messages = $("messages");
let conversationId = null; // the server's memory of this chat
let running = null; // AbortController of the reply being written

class KeyError extends Error {}

function showKeyForm(error = "") {
  localStorage.removeItem(KEY);
  $("key-error").textContent = error;
  $("key-form").hidden = false;
  $("chat").hidden = $("actions").hidden = true;
  $("key").focus();
}

function showChat() {
  $("key-form").hidden = true;
  $("chat").hidden = $("actions").hidden = false;
  if (!messages.childElementCount) add("kora", "Hello! What can I do for you?");
  $("message").focus();
}

// Text only: replies are never treated as HTML.
function add(kind, text) {
  const item = document.createElement("div");
  item.className = `message ${kind}`;
  item.textContent = text;
  messages.append(item);
  messages.scrollTop = messages.scrollHeight;
  return item;
}

async function request(path, body, signal, method = "POST") {
  let response;
  try {
    response = await fetch(path, {
      method,
      headers: { "Content-Type": "application/json", "X-API-Key": localStorage.getItem(KEY) },
      body: body && JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("Can't reach Kora. Check that the server is running.");
  }
  if (response.status === 401 || response.status === 403) {
    throw new KeyError("That key wasn't accepted. Copy it from .env and try again.");
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw problem(typeof data.detail === "string" ? data.detail : `error ${response.status}`);
  }
  return response;
}

const problem = (detail) => new Error(`Something went wrong: ${detail}`);

// Reads the reply line by line. Calls onEvent for progress, returns the "done" event.
async function streamChat(body, signal, onEvent) {
  const response = await request("/chat/stream", body, signal);
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    let chunk;
    try {
      chunk = await reader.read();
    } catch (error) {
      if (error.name === "AbortError") throw error;
      throw new Error("The connection to Kora was lost.");
    }
    if (chunk.done) throw new Error("The reply ended early. Please try again.");
    const lines = (buffer + chunk.value).split("\n");
    buffer = lines.pop();
    for (const line of lines) {
      if (!line) continue;
      const event = JSON.parse(line);
      if (event.type === "done") return event;
      if (event.type === "error") throw problem(event.detail);
      onEvent(event);
    }
  }
}

function showError(error) {
  if (error instanceof KeyError) showKeyForm(error.message);
  else add("kora error", error.message);
}

function addChoices(approval) {
  const isNote = approval.action === "create_note";
  const name = appName(approval.argument);
  if (isNote) add("note", approval.content);
  const row = document.createElement("div");
  row.className = "choices";
  const choose = (label, approve) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    if (!approve) button.className = "quiet";
    button.addEventListener("click", async () => {
      row.remove(); // an approval works only once
      add("user", label);
      try {
        const id = encodeURIComponent(approval.id);
        const { reply } = await (await request(`/approvals/${id}`, { approve })).json();
        const appReply = approve ? `Opening ${name}.` : `OK, I won't open ${name}.`;
        add("kora", isNote ? reply : appReply);
      } catch (error) {
        showError(error);
      }
      $("message").focus();
    });
    row.append(button);
  };
  choose(isNote ? "Yes, save it" : `Yes, open ${name}`, true);
  choose("No", false);
  messages.append(row);
  messages.scrollTop = messages.scrollHeight;
}

$("chat-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (running) {
    running.abort();
    return;
  }
  const text = $("message").value.trim();
  if (!text) return;
  $("message").value = "";
  add("user", text);

  const abort = new AbortController();
  running = abort;
  $("send").textContent = "Stop";
  $("message").required = false; // so Stop works while the box is empty
  messages.setAttribute("aria-busy", "true");
  const bubble = add("kora waiting", "Thinking…");
  const start = Date.now();
  let status = "Thinking…";
  let reply = "";

  const show = () => {
    const atBottom = messages.scrollHeight - messages.scrollTop - messages.clientHeight < 40;
    bubble.classList.toggle("waiting", !reply);
    bubble.textContent = reply || `${status} ${Math.round((Date.now() - start) / 1000)}s`;
    if (atBottom) messages.scrollTop = messages.scrollHeight;
  };
  const timer = setInterval(() => { if (!reply) show(); }, 1000);

  try {
    const body = { message: text, conversation_id: conversationId };
    const data = await streamChat(body, abort.signal, (update) => {
      if (update.type === "text") reply += update.text;
      if (update.type === "reset") reply = "";
      if (update.type === "status") status = update.text;
      show();
    });
    if (running !== abort) return; // the user started a new chat meanwhile
    if (conversationId && data.conversation_id !== conversationId) {
      add("kora waiting", "I was restarted, so I've forgotten our earlier messages.");
    }
    conversationId = data.conversation_id;
    reply = data.reply || "(no reply)";
    show();
    (data.approvals ?? []).forEach(addChoices);
  } catch (error) {
    if (running !== abort) return;
    if (error.name === "AbortError") {
      reply = `${reply}\n(stopped)`.trim();
      show();
    } else {
      bubble.remove();
      showError(error);
    }
  } finally {
    clearInterval(timer);
    if (running === abort) finish();
  }
});

function finish() {
  running = null;
  $("send").textContent = "Send";
  $("message").required = true;
  messages.removeAttribute("aria-busy");
  if (!$("chat").hidden) $("message").focus();
}

function describe({ action, argument }) {
  if (action === "open_app") return `Open ${appName(argument)}`;
  if (action === "list_files") {
    return [".", "/", ""].includes(argument) ? "List your files" : `List files in ${argument}`;
  }
  if (action === "find_files") return `Find “${argument}”`;
  if (action === "create_note") return `Save note ${argument}`;
  if (action === "get_date_time") return "Check the date and time";
  if (action === "read_file") return `Read ${argument}`;
  if (action === "shell") return `Run “${argument}”`;
  return `${action} ${argument}`;
}

const OUTCOMES = {
  asked: "Asked for your approval", done: "Done", failed: "Failed", refused: "You said no",
};

$("show-activity").addEventListener("click", async () => {
  const list = $("activity-list");
  const note = $("activity-note");
  list.replaceChildren();
  note.className = "waiting";
  note.textContent = "Loading…";
  $("activity").showModal();
  try {
    const entries = await (await request("/activity", undefined, undefined, "GET")).json();
    note.textContent = entries.length ? "" : "Nothing yet. Actions will show up here.";
    for (const entry of entries) {
      const item = document.createElement("li");
      const info = document.createElement("small");
      item.textContent = describe(entry);
      const outcome = OUTCOMES[entry.outcome] ?? entry.outcome;
      const via = entry.source === "api" ? " · requested directly, not in chat" : "";
      info.textContent = `${new Date(entry.time).toLocaleString()} · ${outcome}${via}`;
      item.append(info);
      if (entry.detail) {
        const detail = document.createElement("small");
        detail.className = "error";
        detail.textContent = entry.detail;
        item.append(detail);
      }
      list.append(item);
    }
  } catch (error) {
    if (error instanceof KeyError) {
      $("activity").close();
      showKeyForm(error.message);
      return;
    }
    note.className = "error";
    note.textContent = error.message;
  }
});

$("key-form").addEventListener("submit", (event) => {
  event.preventDefault();
  // Accept the whole line from .env, or the value with quotes around it.
  const key = $("key").value.trim().replace(/^API_KEY=/, "").replace(/^["']|["']$/g, "");
  if (!key) return;
  localStorage.setItem(KEY, key);
  $("key").value = "";
  showChat();
});

$("new-chat").addEventListener("click", () => {
  conversationId = null;
  if (running) {
    running.abort();
    finish();
  }
  messages.replaceChildren();
  showChat();
});

$("change-key").addEventListener("click", () => showKeyForm());

if (localStorage.getItem(KEY)) showChat();
else showKeyForm();
