"use client";

import { type FormEvent, useState } from "react";

import { type ChatMessage, streamChat } from "@/lib/api";

export default function Chat() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault(); // stop the browser from reloading the page
    const text = draft.trim();
    if (!text || sending) return;

    const conversation: ChatMessage[] = [
      ...messages,
      { role: "user", content: text },
    ];
    setMessages(conversation);
    setDraft("");
    setError(null);
    setSending(true);

    try {
      let reply = "";
      await streamChat(conversation, (text) => {
        reply += text;
        setMessages([...conversation, { role: "assistant", content: reply }]);
      });
    } catch (error) {
      // Remove the unfinished exchange, and put the user's text back in the box
      // so it is not lost.
      setMessages(messages);
      setDraft(text);
      setError(error instanceof Error ? error.message : String(error));
    } finally {
      setSending(false);
    }
  }

  function startNewChat() {
    setMessages([]);
    setError(null);
  }

  return (
    <section className="flex w-full max-w-2xl flex-1 flex-col gap-4">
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
        <button
          type="button"
          onClick={startNewChat}
          disabled={sending || messages.length === 0}
          className="rounded-lg border border-zinc-300 px-4 py-2 disabled:opacity-50 dark:border-zinc-700"
        >
          New chat
        </button>
      </form>
    </section>
  );
}
