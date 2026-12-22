"use client";

// What the account forms share (S19, ADR-0032): the checks made before anything is sent (the
// API has the last word), and the answer "a link left", the same whatever the address.
import { fr } from "@/i18n/fr";
import { refusal } from "@/components/intake";

// The address rule of the API (domain/moderation.py clean_email, domain/accounts.py
// account_email), for an account's address, which is plain ASCII so that two mailboxes never
// look alike. Before the "@": letters, digits and !#$%&'*+-/=?^_`{|}~. (nothing a mail header
// would read as more than this one address); after it, two labels or more of letters, digits
// and "-", joined by dots.
const EMAIL = /^[A-Za-z0-9!#$%&'*+\-/=?^_`{|}~.]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$/;
// "=?utf-8?q?…?=": a mail header would decode it into another address.
const ENCODED_WORD = "=?";
// The handle rule of the API (domain/accounts.py), once lowered.
const HANDLE = /^[a-z0-9][a-z0-9_-]{1,30}$/;
// The handles the API keeps for the site, and the prefix of a deleted account's handle
// (domain/accounts.py RESERVED_HANDLES, ANONYMOUS_HANDLE_PREFIX).
const RESERVED_HANDLES = new Set(["admin", "moderation", "paroles"]);
const ANONYMOUS_HANDLE_PREFIX = "deleted-user-";
/** The role the API gives the accounts that decide the contributions (S25). */
export const MODERATOR_ROLE = "moderator";
/** The role of a person account that sends files of entries (S37, ADR-0037). */
export const IMPORTER_ROLE = "importer";

export const EMAIL_MAX_CHARS = 254;
export const HANDLE_MAX_CHARS = 31;

/** Whether an address may be an account's, as the API decides it. */
export function isAccountEmail(email: string): boolean {
  const trimmed = email.trim();
  const local = trimmed.slice(0, trimmed.indexOf("@"));
  return trimmed.length <= EMAIL_MAX_CHARS && EMAIL.test(trimmed) && !local.includes(ENCODED_WORD);
}

/** The handle as the API keeps it: trimmed and lowered. */
export function cleanHandle(handle: string): string {
  return handle.trim().toLowerCase();
}

export function isHandle(handle: string): boolean {
  return HANDLE.test(cleanHandle(handle));
}

/** Whether the API keeps this handle for the site (or for a deleted account). */
export function isReservedHandle(handle: string): boolean {
  const cleaned = cleanHandle(handle);
  return RESERVED_HANDLES.has(cleaned) || cleaned.startsWith(ANONYMOUS_HANDLE_PREFIX);
}

/** What the account forms say of a refusal of the API (409 is said by each form). */
export function accountRefusal(error: unknown): string {
  return refusal(error, fr.account.errors);
}

// A stable callback: React calls it when the answer appears.
function focusOnMount(node: HTMLElement | null): void {
  node?.focus();
}

/** The answer to a request for a link: it takes the place of the form, and the keyboard. */
export function LinkSentNotice({ validForS }: { validForS: number }) {
  return (
    <p role="status" tabIndex={-1} ref={focusOnMount}>
      {fr.account.sent(Math.round(validForS / 60))}
    </p>
  );
}
