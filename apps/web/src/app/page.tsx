import HealthStatus from "@/components/HealthStatus";

export default function Home() {
  return (
    <main className="flex flex-1 flex-col items-center justify-center gap-8 p-8">
      <div className="text-center">
        <h1 className="text-4xl font-bold tracking-tight">DevMind</h1>
        <p className="mt-2 text-zinc-500">Day 1: web app ↔ API connectivity</p>
      </div>
      <HealthStatus />
    </main>
  );
}
