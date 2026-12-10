"use client";

import { useEffect, useState } from "react";

import { API_URL, getHealth, type HealthResponse } from "@/lib/api";

type Status =
  | { state: "loading" }
  | { state: "connected"; health: HealthResponse }
  | { state: "error"; message: string };

export default function HealthStatus() {
  const [status, setStatus] = useState<Status>({ state: "loading" });
  // Bumping this number re-runs the check (used by the "Check again" button).
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();

    getHealth(controller.signal)
      .then((health) => setStatus({ state: "connected", health }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return; // we cancelled it ourselves
        const message = error instanceof Error ? error.message : String(error);
        setStatus({ state: "error", message });
      });

    // Cleanup: cancel the request if the component goes away first.
    return () => controller.abort();
  }, [attempt]);

  function checkAgain() {
    setStatus({ state: "loading" });
    setAttempt((n) => n + 1);
  }

  return (
    <section className="w-full max-w-md rounded-xl border border-zinc-200 bg-white p-6 shadow-sm dark:border-zinc-800 dark:bg-zinc-900">
      <h2 className="text-sm font-medium text-zinc-500">API status</h2>

      {status.state === "loading" && (
        <p className="mt-2 text-lg">Checking…</p>
      )}

      {status.state === "connected" && (
        <>
          <p className="mt-2 text-lg font-semibold text-green-600">
            API connected ✅
          </p>
          <p className="mt-1 text-sm text-zinc-500">
            {status.health.service} v{status.health.version} ·{" "}
            {status.health.environment}
          </p>
        </>
      )}

      {status.state === "error" && (
        <>
          <p className="mt-2 text-lg font-semibold text-red-600">
            API not reachable ❌
          </p>
          <p className="mt-1 text-sm text-zinc-500">
            Tried {API_URL}/health — {status.message}
          </p>
        </>
      )}

      <button
        type="button"
        onClick={checkAgain}
        disabled={status.state === "loading"}
        className="mt-4 rounded-lg border border-zinc-300 px-3 py-1.5 text-sm hover:bg-zinc-100 disabled:opacity-50 dark:border-zinc-700 dark:hover:bg-zinc-800"
      >
        Check again
      </button>
    </section>
  );
}
