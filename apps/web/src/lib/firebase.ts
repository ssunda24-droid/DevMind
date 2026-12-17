// Firebase setup for signing in. These values are public by design: they only
// identify the Firebase project. The API's token check is what protects data.
import { getApps, initializeApp } from "firebase/app";
import { type Auth, getAuth } from "firebase/auth";

// Written out one by one: Next.js only bakes in NEXT_PUBLIC_ values it can see
// written in full like this.
const config = {
  apiKey: process.env.NEXT_PUBLIC_FIREBASE_API_KEY,
  authDomain: process.env.NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN,
  projectId: process.env.NEXT_PUBLIC_FIREBASE_PROJECT_ID,
  appId: process.env.NEXT_PUBLIC_FIREBASE_APP_ID,
};

export const firebaseConfigured = Object.values(config).every(Boolean);

let auth: Auth | null = null;

export function getFirebaseAuth(): Auth {
  if (!firebaseConfigured) {
    throw new Error("Sign-in is not set up: see the README (Firebase).");
  }
  auth ??= getAuth(getApps()[0] ?? initializeApp(config));
  return auth;
}
