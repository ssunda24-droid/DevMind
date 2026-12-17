"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";

import ConversationList from "@/components/ConversationList";
import {
  type ChatMessage,
  type ConversationSummary,
  deleteConversation,
  getConversation,
  getUsage,
  listConversations,
  streamChat,
  type Usage,
} from "@/lib/api";

function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export default function Chat() {
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeId, setActiveId] = useState<number | null>(null); // null = new chat
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  // What the agent is doing right now (shown only while it works; not saved).
  const [steps, setSteps] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [usage, setUsage] = useState<Usage | null>(null);
  // The chat the user most recently clicked. If they click quickly, an older,
  // slower load must not replace the newer one.
  const latestOpen = useRef<number | null>(null);

  function refreshList() {
    listConversations()
      .then(setConversations)
      .catch((error) => setError(messageOf(error)));
  }

  function refreshUsage() {
    // Only informational, so a failure here shouldn't show an error.
    getUsage()
      .then(setUsage)
      .catch(() => setUsage(null));
  }

  // Load the saved chats and today's allowance once, when the page opens.
  useEffect(() => {
    listConversations()
      .then(setConversations)
      .catch((error) => setError(messageOf(error)));
    getUsage()
      .then(setUsage)
      .catch(() => setUsage(null));
  }, []);

  async function openConversation(id: number) {
    latestOpen.current = id;
    setError(null);
    try {
      const conversation = await getConversation(id);
      if (latestOpen.current !== id) return; // the user clicked something else
      setActiveId(id);
      setMessages(conversation.messages);
    } catch (error) {
      if (latestOpen.current === id) setError(messageOf(error));
    }
  }

  function startNewChat() {
    latestOpen.current = null;
    setActiveId(null);
    setMessages([]);
    setError(null);
  }

  async function removeConversation(id: number) {
    if (!window.confirm("Delete this chat? This cannot be undone.")) return;
    try {
      await deleteConversation(id);
      if (id === activeId) startNewChat();
      refreshList();
    } catch (error) {
      setError(messageOf(error));
    }
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault(); // stop the browser from reloading the page
    const text = draft.trim();
    if (!text || sending) return;

    const withQuestion: ChatMessage[] = [
      ...messages,
      { role: "user", content: text },
    ];
    setMessages(withQuestion);
    setDraft("");
    setError(null);
    setSending(true);
    setSteps([]);

    try {
      let reply = "";
      const id = await streamChat(
        activeId,
        text,
        (piece) => {
          reply += piece;
          setMessages([...withQuestion, { role: "assistant", content: reply }]);
        },
        (label) => setSteps((previous) => [...previous, label]),
      );
      setActiveId(id); // a new chat now has an id
      refreshList(); // new title, and this chat moves to the top
    } catch (error) {
      // Nothing was saved, so undo the screen too, and put the user's text back
      // in the box so it is not lost.
      setMessages(messages);
      setDraft(text);
      setError(messageOf(error));
    } finally {
      setSending(false);
      setSteps([]);
      refreshUsage(); // every attempt counts, even one that failed
    }
  }

  return (
    <div className="flex w-full max-w-5xl flex-1 flex-col gap-6 md:flex-row">
      <ConversationList
        conversations={conversations}
        activeId={activeId}
        disabled={sending}
        onNew={startNewChat}
        onOpen={openConversation}
        onDelete={removeConversation}
      />

      <section className="flex min-w-0 flex-1 flex-col gap-4">
        <div
          aria-live="polite"
          aria-busy={sending}
          className="flex flex-1 flex-col gap-3"
        >
          {messages.length === 0 && (
            <p className="m-auto text-zinc-500">Ask DevMind anything.</p>
          )}
          {messages.map((message, index) => (
            <p
              key={index}
              className={`max-w-[85%] whitespace-pre-wrap break-words rounded-2xl px-4 py-2 ${
                message.role === "user"
                  ? "self-end bg-blue-600 text-white"
                  : "self-start bg-zinc-100 dark:bg-zinc-800"
              }`}
            >
              {message.content}
            </p>
          ))}
          {sending && steps.length > 0 && (
            <ul className="flex flex-col gap-1 text-sm text-zinc-500">
              {steps.map((step, index) => (
                <li key={index}>{step}</li>
              ))}
            </ul>
          )}
          {sending && messages.at(-1)?.role === "user" && (
            <p className="text-zinc-500">Thinking…</p>
          )}
        </div>

        {error && (
          <p role="alert" className="text-red-600">
            {error}
          </p>
        )}

        <form onSubmit={handleSubmit} className="flex gap-2">
          <input
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            disabled={sending}
            maxLength={4000}
            aria-label="Message"
            placeholder="Type a message"
            className="min-w-0 flex-1 rounded-lg border border-zinc-300 bg-transparent px-3 py-2 dark:border-zinc-700"
          />
          <button
            type="submit"
            disabled={sending || !draft.trim()}
            className="rounded-lg bg-blue-600 px-4 py-2 text-white disabled:opacity-50"
          >
            Send
          </button>
        </form>
        {usage && (
          <p className="text-xs text-zinc-500">
            {Math.max(usage.limit - usage.used, 0)} of {usage.limit} messages
            left today
          </p>
        )}
      </section>
    </div>
  );
}
