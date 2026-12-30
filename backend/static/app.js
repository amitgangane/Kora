"use strict";

const KEY = "kora-api-key";
const APP_NAMES = {
  calc: "Calculator", mspaint: "Paint", notepad: "Notepad", explorer: "File Explorer",
};
const $ = (id) => document.getElementById(id);
const messages = $("messages");
let conversationId = null; // the server's memory of this chat
let chatNumber = 0; // goes up with each new chat, so late replies can be dropped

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

async function post(path, body) {
  let response;
  try {
    response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-API-Key": localStorage.getItem(KEY) },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error("Can't reach Kora. Check that the server is running.");
  }
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 || response.status === 403) {
    throw new KeyError("That key wasn't accepted. Copy it from .env and try again.");
  }
  if (!response.ok) {
    const detail = typeof data.detail === "string" ? data.detail : `error ${response.status}`;
    throw new Error(`Something went wrong: ${detail}`);
  }
  return data;
}

function showError(error) {
  if (error instanceof KeyError) showKeyForm(error.message);
  else add("kora error", error.message);
}

function addChoices(approval) {
  const name = APP_NAMES[approval.argument.toLowerCase()] ?? approval.argument;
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
        await post(`/approvals/${id}`, { approve });
        add("kora", approve ? `Opening ${name}.` : `OK, I won't open ${name}.`);
      } catch (error) {
        showError(error);
      }
      $("message").focus();
    });
    row.append(button);
  };
  choose(`Yes, open ${name}`, true);
  choose("No", false);
  messages.append(row);
  messages.scrollTop = messages.scrollHeight;
}

$("chat-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = $("message").value.trim();
  if (!text || $("send").disabled) return;
  $("message").value = "";
  $("send").disabled = true;
  add("user", text);
  const waiting = add("kora waiting", "Thinking…");
  const start = Date.now();
  const chat = chatNumber;
  const timer = setInterval(() => {
    waiting.textContent = `Thinking… ${Math.round((Date.now() - start) / 1000)}s`;
  }, 1000);
  try {
    const data = await post("/chat", {
      message: text, conversation_id: conversationId,
    });
    if (chat !== chatNumber) return; // the user started a new chat meanwhile
    waiting.remove();
    if (conversationId && data.conversation_id !== conversationId) {
      add("kora waiting", "I was restarted, so I've forgotten our earlier messages.");
    }
    conversationId = data.conversation_id;
    add("kora", data.reply || "(no reply)");
    (data.approvals ?? []).forEach(addChoices);
  } catch (error) {
    if (chat !== chatNumber) return;
    waiting.remove();
    showError(error);
  } finally {
    clearInterval(timer);
    $("send").disabled = false;
    if (!$("chat").hidden) $("message").focus();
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
  chatNumber += 1;
  messages.replaceChildren();
  showChat();
});

$("change-key").addEventListener("click", () => showKeyForm());

if (localStorage.getItem(KEY)) showChat();
else showKeyForm();
