import Link from "next/link";

import Chat from "@/components/Chat";
import SignInGate from "@/components/SignInGate";

export default function ChatPage() {
  return (
    <main className="flex flex-1 flex-col items-center gap-6 p-6">
      <header className="flex w-full max-w-5xl items-center justify-between">
        <h1 className="text-2xl font-bold">DevMind Chat</h1>
        <Link href="/" className="text-sm text-zinc-500 hover:underline">
          Home
        </Link>
      </header>
      <SignInGate>
        <Chat />
      </SignInGate>
    </main>
  );
}
