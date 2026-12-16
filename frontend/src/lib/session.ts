"use client";

// Who is signed in, as the browser knows it (S19, ADR-0032). The session lives in a cookie no
// script reads: the API says who it is. Every reader (the header, the account page) sees a
// change at once: signing in, out, or deleting the account. The API is asked again when the
// page comes back into view: a change made in another tab, or a failure that passed, shows.
import { useSyncExternalStore } from "react";
import { getSession, type SignedInAccount } from "@/lib/paroles";

export type SessionState =
  | { status: "unknown" }
  | { status: "signed-out" }
  | { status: "signed-in"; account: SignedInAccount };

const UNKNOWN: SessionState = { status: "unknown" };
const SIGNED_OUT: SessionState = { status: "signed-out" };

let state: SessionState = UNKNOWN;
// Counts every change and every question to the API: an answer is kept only if nothing
// happened since it was asked (a sign-out made meanwhile is newer than it).
let version = 0;
const readers = new Set<() => void>();

function change(next: SessionState): void {
  version += 1;
  state = next;
  for (const changed of readers) changed();
}

function onVisibilityChange(): void {
  if (document.visibilityState === "visible") void refreshSession();
}

function subscribe(changed: () => void): () => void {
  if (readers.size === 0) document.addEventListener("visibilitychange", onVisibilityChange);
  readers.add(changed);
  return () => {
    readers.delete(changed);
    if (readers.size === 0) {
      document.removeEventListener("visibilitychange", onVisibilityChange);
    }
  };
}

/** Set who is signed in (`null`: nobody), for every reader. */
export function setSession(account: SignedInAccount | null): void {
  change(account === null ? SIGNED_OUT : { status: "signed-in", account });
}

/**
 * Ask the API who is signed in. A failure reads as nobody: the header offers to sign in (and
 * asks again when the page comes back into view). An answer older than a change made since it
 * was asked, or than a newer question, is dropped.
 */
export async function refreshSession(): Promise<void> {
  const asked = ++version;
  let account: SignedInAccount | null;
  try {
    account = (await getSession()).account ?? null;
  } catch {
    account = null;
  }
  if (asked === version) setSession(account);
}

/** Forget what is known (tests, and a page that must ask again). */
export function forgetSession(): void {
  change(UNKNOWN);
}

/** Who is signed in; "unknown" on the server and until the API answered. */
export function useSession(): SessionState {
  return useSyncExternalStore(
    subscribe,
    () => state,
    () => UNKNOWN,
  );
}
