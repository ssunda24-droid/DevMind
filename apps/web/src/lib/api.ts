// The one place in the web app that knows how to talk to the DevMind API.

// NEXT_PUBLIC_ values are baked into the browser code when the app is built.
import { getFirebaseAuth } from "@/lib/firebase";

export const API_URL =
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// Mirrors HealthResponse in services/api/src/devmind_api/api/routes/health.py
export type HealthResponse = {
  status: string;
  service: string;
  version: string;
  environment: "development" | "test" | "production";
};

export async function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  const response = await fetch(`${API_URL}/health`, { signal });
  if (!response.ok) {
    throw new Error(`API responded with status ${response.status}`);
  }
  return response.json();
}

// Mirrors Source in services/api/src/devmind_api/agents/sources.py:
// part of a file the agent read for an answer.
export type Source = {
  repo: string;
  path: string;
  start_line: number;
  end_line: number;
  url: string; // opens those lines on GitHub
};

// Mirrors SavedMessage in services/api/src/devmind_api/api/routes/conversations.py
export type ChatMessage = {
  role: "user" | "assistant";
  content: string;
  sources?: Source[]; // answers only; missing while a reply is streaming
};

// Mirror the models in services/api/src/devmind_api/api/routes/conversations.py
export type ConversationSummary = { id: number; title: string };
export type Conversation = ConversationSummary & { messages: ChatMessage[] };

// The signed-in user's Firebase ID token (the "wristband"). Firebase renews
// it automatically when it is about to expire.
async function currentToken(): Promise<string> {
  const user = getFirebaseAuth().currentUser;
  if (!user) throw new Error("Please sign in.");
  return user.getIdToken();
}

// Calls the API as the signed-in user and returns the response, or throws an
// Error with a message that is fine to show to the user.
async function callApi(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${await currentToken()}`);

  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, { ...init, headers });
  } catch {
    throw new Error("Could not reach the API. Is it running?");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(
      typeof body?.detail === "string"
        ? body.detail
        : `The API responded with status ${response.status}`,
    );
  }
  return response;
}

export async function listConversations(): Promise<ConversationSummary[]> {
  return (await callApi("/conversations")).json();
}

export async function getConversation(id: number): Promise<Conversation> {
  return (await callApi(`/conversations/${id}`)).json();
}

export async function deleteConversation(id: number): Promise<void> {
  await callApi(`/conversations/${id}`, { method: "DELETE" });
}

// Mirrors UsageResponse in services/api/src/devmind_api/api/routes/usage.py
export type Usage = { used: number; limit: number };

export async function getUsage(): Promise<Usage> {
  return (await callApi("/usage")).json();
}

// Mirrors the events described in services/api/src/devmind_api/api/routes/chat.py
type ChatEvent =
  | { type: "text"; text: string }
  | { type: "step"; label: string } // the agent is using a tool
  | { type: "done"; conversation_id: number; sources: Source[] }
  | { type: "error"; message: string };

const CUT_OFF = "The reply was cut off. Please try again.";

type StreamOptions = {
  onText: (text: string) => void; // each piece of the reply as it arrives
  onStep?: (label: string) => void; // the agent used a tool ("📄 Reading …")
  signal?: AbortSignal; // abort it to stop the reply
};

// Adds a message to a conversation (or starts a new one when conversationId is
// null) and streams the reply. Once the reply is complete and saved, returns
// the conversation's id and the files the agent read. If it is stopped, the
// server saves nothing.
export async function streamChat(
  conversationId: number | null,
  content: string,
  { onText, onStep, signal }: StreamOptions,
): Promise<{ conversationId: number; sources: Source[] }> {
  const response = await callApi("/chat", {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ conversation_id: conversationId, content }),
  });
  if (!response.body) throw new Error(CUT_OFF);

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read().catch(() => {
      throw new Error(CUT_OFF); // the connection dropped
    });
    if (done) throw new Error(CUT_OFF); // ended without a "done" event

    // The network can split a line in half, so keep the unfinished end in
    // the buffer until the rest of it arrives.
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";

    for (const line of lines) {
      const event: ChatEvent = JSON.parse(line);
      if (event.type === "done") {
        return { conversationId: event.conversation_id, sources: event.sources };
      }
      if (event.type === "error") throw new Error(event.message);
      if (event.type === "step") onStep?.(event.label);
      else onText(event.text);
    }
  }
}
