// The one place in the web app that knows how to talk to the DevMind API.

// NEXT_PUBLIC_ values are baked into the browser code when the app is built.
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

// Mirrors ChatMessage in services/api/src/devmind_api/integrations/llm/base.py
export type ChatMessage = {
  role: "user" | "assistant";
  content: string;
};

// The AI only sees what we send, so we include recent messages every time.
// An odd number makes the list start and end with a message from the user.
const MAX_MESSAGES_SENT = 11;

// Mirrors the events described in services/api/src/devmind_api/api/routes/chat.py
type ChatEvent =
  | { type: "text"; text: string }
  | { type: "done" }
  | { type: "error"; message: string };

const CUT_OFF = "The reply was cut off. Please try again.";

// Sends the conversation and calls onText with each piece of the reply as it
// arrives. Finishes when the reply is complete; throws if anything goes wrong.
export async function streamChat(
  messages: ChatMessage[],
  onText: (text: string) => void,
): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages: messages.slice(-MAX_MESSAGES_SENT) }),
    });
  } catch {
    throw new Error("Could not reach the API. Is it running?");
  }

  if (!response.ok || !response.body) {
    const body = await response.json().catch(() => null);
    throw new Error(
      typeof body?.detail === "string"
        ? body.detail
        : `The API responded with status ${response.status}`,
    );
  }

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
      if (event.type === "done") return;
      if (event.type === "error") throw new Error(event.message);
      onText(event.text);
    }
  }
}
