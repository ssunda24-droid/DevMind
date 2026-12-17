"use client";

import {
  GoogleAuthProvider,
  onAuthStateChanged,
  signInWithPopup,
  signOut,
  type User,
} from "firebase/auth";
import { type ReactNode, useEffect, useState } from "react";

import { firebaseConfigured, getFirebaseAuth } from "@/lib/firebase";

// Shows a "Sign in with Google" screen until someone is signed in, then shows
// `children` with a small "signed in as ... / Sign out" bar above them.
export default function SignInGate({ children }: { children: ReactNode }) {
  // undefined = still checking (Firebase remembers sign-ins between visits)
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!firebaseConfigured) return;
    // Firebase calls setUser now, and again whenever someone signs in or out.
    // The function it returns stops listening when this component goes away.
    return onAuthStateChanged(getFirebaseAuth(), setUser);
  }, []);

  async function signIn() {
    setError(null);
    try {
      await signInWithPopup(getFirebaseAuth(), new GoogleAuthProvider());
    } catch (error) {
      const code = (error as { code?: string }).code;
      if (code === "auth/popup-closed-by-user") return; // they changed their mind
      setError(
        code === "auth/popup-blocked"
          ? "Your browser blocked the sign-in window. Allow pop-ups for this site."
          : "Sign-in didn't work. Please try again.",
      );
    }
  }

  if (!firebaseConfigured) {
    return (
      <p className="m-auto text-red-600">
        Sign-in is not set up yet: add the Firebase values to apps/web/.env.local
        (see the README).
      </p>
    );
  }

  if (user === undefined) {
    return <p className="m-auto text-zinc-500">Loading…</p>;
  }

  if (user === null) {
    return (
      <div className="m-auto flex flex-col items-center gap-4 text-center">
        <p className="text-zinc-500">Sign in to chat with DevMind.</p>
        <button
          type="button"
          onClick={signIn}
          className="rounded-lg bg-blue-600 px-5 py-2.5 font-medium text-white hover:bg-blue-700"
        >
          Sign in with Google
        </button>
        {error && (
          <p role="alert" className="text-red-600">
            {error}
          </p>
        )}
      </div>
    );
  }

  return (
    <>
      <div className="flex w-full max-w-5xl items-center justify-end gap-3 text-sm text-zinc-500">
        <span className="truncate">Signed in as {user.displayName ?? user.email}</span>
        <button
          type="button"
          onClick={() => signOut(getFirebaseAuth())}
          className="rounded-lg border border-zinc-300 px-3 py-1 hover:bg-zinc-100 dark:border-zinc-700 dark:hover:bg-zinc-800"
        >
          Sign out
        </button>
      </div>
      {/* The key makes React rebuild everything inside when the person changes,
          so nothing from one person's chats is left on screen for the next. */}
      <div key={user.uid} className="contents">
        {children}
      </div>
    </>
  );
}
