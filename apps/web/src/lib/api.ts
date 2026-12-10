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
