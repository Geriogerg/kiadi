"use client";

// Who is signed in, as the browser knows it (S19, ADR-0032). The session lives in a cookie no
// script reads: the API says who it is. Every reader (the header, the account page) sees a
// change at once: signing in, out, or deleting the account.
import { useSyncExternalStore } from "react";
import { getSession, type SignedInAccount } from "@/lib/paroles";

export type SessionState =
  | { status: "unknown" }
  | { status: "signed-out" }
  | { status: "signed-in"; account: SignedInAccount };

const UNKNOWN: SessionState = { status: "unknown" };
const SIGNED_OUT: SessionState = { status: "signed-out" };

let state: SessionState = UNKNOWN;
const readers = new Set<() => void>();

function subscribe(changed: () => void): () => void {
  readers.add(changed);
  return () => readers.delete(changed);
}

/** Set who is signed in (`null`: nobody), for every reader. */
export function setSession(account: SignedInAccount | null): void {
  state = account === null ? SIGNED_OUT : { status: "signed-in", account };
  for (const changed of readers) changed();
}

/** Ask the API who is signed in. A failure reads as nobody: the header offers to sign in. */
export async function refreshSession(): Promise<void> {
  try {
    setSession((await getSession()).account ?? null);
  } catch {
    setSession(null);
  }
}

/** Forget what is known (tests, and a page that must ask again). */
export function forgetSession(): void {
  state = UNKNOWN;
  for (const changed of readers) changed();
}

/** Who is signed in; "unknown" on the server and until the API answered. */
export function useSession(): SessionState {
  return useSyncExternalStore(
    subscribe,
    () => state,
    () => UNKNOWN,
  );
}
