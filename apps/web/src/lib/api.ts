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

export async function sendChat(messages: ChatMessage[]): Promise<string> {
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

  const body = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      typeof body?.detail === "string"
        ? body.detail
        : `The API responded with status ${response.status}`,
    );
  }
  return body.reply;
}
