"use client";

// What the account forms share (S19, ADR-0032): the checks made before anything is sent (the
// API has the last word), and the answer "a link left", the same whatever the address.
import { fr } from "@/i18n/fr";
import { refusal } from "@/components/intake";

// An account address is plain ASCII (domain/accounts.py): two mailboxes never look alike.
const EMAIL = /^[\x21-\x7e]+@[\x21-\x7e]+$/;
// The handle rule of the API (domain/accounts.py), once lowered.
const HANDLE = /^[a-z0-9][a-z0-9_-]{1,30}$/;
export const EMAIL_MAX_CHARS = 254;
export const HANDLE_MAX_CHARS = 31;

/** Whether an address may be an account's: an address, in plain ASCII. */
export function isAccountEmail(email: string): boolean {
  return EMAIL.test(email.trim());
}

/** The handle as the API keeps it: trimmed and lowered. */
export function cleanHandle(handle: string): string {
  return handle.trim().toLowerCase();
}

export function isHandle(handle: string): boolean {
  return HANDLE.test(cleanHandle(handle));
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
