"use client";

// What the two forms a reader can send share (roadmap S15): the report and the request for a
// right of reply both name their content by the address of the page, are refused in the same
// ways and are answered by a receipt.
import Link from "next/link";
import { useSyncExternalStore } from "react";
import { fr } from "@/i18n/fr";
import { ApiError, type Receipt } from "@/lib/paroles";
import { link } from "@/components/styles";

// The bounds of a name and of an address in the API (domain/moderation.py).
export const NAME_MAX_CHARS = 200;
export const EMAIL_MAX_CHARS = 254;
const ID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

function onAddressChange(changed: () => void): () => void {
  window.addEventListener("popstate", changed);
  return () => window.removeEventListener("popstate", changed);
}

/**
 * The query of the address (`?parole=<id>`), read in the browser: the page itself stays
 * static. `null` on the server, where the address is not known yet.
 */
export function useAddressQuery(): URLSearchParams | null {
  const search = useSyncExternalStore(
    onAddressChange,
    () => window.location.search,
    () => null,
  );
  return search === null ? null : new URLSearchParams(search);
}

function never(): () => void {
  return () => {};
}

/** Whether the page runs in the browser: `false` on the server and while the page hydrates. */
export function useInBrowser(): boolean {
  return useSyncExternalStore(
    never,
    () => true,
    () => false,
  );
}

/**
 * What the server sends in place of a form: the form is made in the browser, which alone knows
 * the query of the address. A browser that runs no script shows this instead of nothing.
 */
export function NoScript() {
  return (
    <noscript>
      <p>{fr.intake.noScript}</p>
    </noscript>
  );
}

/** The identifier the address gives under `name`; `null` when it is absent or is not one. */
export function addressId(query: URLSearchParams, name: string): string | null {
  const value = query.get(name);
  return value !== null && ID.test(value) ? value : null;
}

/** What a form says of each way the API refuses what it sends. */
export interface Refusals {
  invalid: string;
  gone: string;
  limited: (minutes: number) => string;
  unavailable: string;
  other: string;
}

export function refusal(error: unknown, messages: Refusals): string {
  if (!(error instanceof ApiError)) return messages.other;
  if (error.status === 422) return messages.invalid;
  if (error.status === 404) return messages.gone;
  if (error.status === 429) return messages.limited(Math.ceil((error.retryAfterS ?? 60) / 60));
  if (error.status === 503) return messages.unavailable;
  return messages.other;
}

/** Put the keyboard on the control a form refuses: its error is then read with its label. */
export function focusControl(controlId: string): void {
  document.getElementById(controlId)?.focus();
}

// A stable callback: React calls it when the receipt appears, not at each render.
function focusOnMount(node: HTMLElement | null): void {
  node?.focus();
}

/**
 * The answer to a form that was sent: its reference, and what became of the acknowledgment.
 * It takes the place of the form, so it takes the keyboard too: a screen reader reads it, and
 * the next Tab starts from it.
 */
export function Receipted({
  receipt,
  sent,
  acknowledgment,
}: {
  receipt: Receipt;
  sent: string;
  acknowledgment: string;
}) {
  return (
    <div role="status" tabIndex={-1} ref={focusOnMount} className="flex flex-col gap-2">
      <p>{sent}</p>
      <p>
        {fr.intake.reference}
        {fr.colon}
        <code className="[overflow-wrap:anywhere]">{receipt.reference}</code>
      </p>
      <p>{acknowledgment}</p>
    </div>
  );
}

/** A form opened without the content it is about: where to start from. */
export function NoTarget({ text, start }: { text: string; start: string }) {
  return (
    <>
      <p>{text}</p>
      <p>
        <Link href="/recherche" className={link}>
          {start}
        </Link>
      </p>
    </>
  );
}
