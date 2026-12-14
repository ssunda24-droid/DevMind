import Link from "next/link";

import HealthStatus from "@/components/HealthStatus";

export default function Home() {
  return (
    <main className="flex flex-1 flex-col items-center justify-center gap-8 p-8">
      <div className="text-center">
        <h1 className="text-4xl font-bold tracking-tight">DevMind</h1>
        <p className="mt-2 text-zinc-500">An AI assistant for developers</p>
      </div>
      <Link
        href="/chat"
        className="rounded-lg bg-blue-600 px-5 py-2.5 font-medium text-white hover:bg-blue-700"
      >
        Start chatting
      </Link>
      <HealthStatus />
    </main>
  );
}
