"use client";

import Link from "next/link";
import { useId, useState, type FormEvent } from "react";
import { fr } from "@/i18n/fr";
import { ApiError, requestSignUp } from "@/lib/paroles";
import {
  accountRefusal,
  cleanHandle,
  EMAIL_MAX_CHARS,
  HANDLE_MAX_CHARS,
  isAccountEmail,
  isHandle,
  isReservedHandle,
  LinkSentNotice,
} from "@/components/account-common";
import { focusControl, NoScript, useInBrowser } from "@/components/intake";
import { button, control, link, muted } from "@/components/styles";

type Field = "email" | "handle" | "terms" | null;

/**
 * "Créer un compte": the address the link goes to, a handle, and the acceptance of the CGU of
 * this build (``termsVersion``, read on the server). The account exists once the mailed link is
 * opened.
 */
export function SignUpForm({ termsVersion }: { termsVersion: string }) {
  const id = useId();
  const inBrowser = useInBrowser();
  const [email, setEmail] = useState("");
  const [handle, setHandle] = useState("");
  const [accepted, setAccepted] = useState(false);
  const [sending, setSending] = useState(false);
  const [validForS, setValidForS] = useState<number | null>(null);
  const [error, setError] = useState<{ field: Field; message: string } | null>(null);
  const controls = { email: `${id}-email`, handle: `${id}-handle`, terms: `${id}-terms` };

  function refuse(field: Exclude<Field, null>, message: string): void {
    setError({ field, message });
    focusControl(controls[field]);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (sending) return;
    if (!isAccountEmail(email)) return refuse("email", fr.account.errors.email);
    if (!isHandle(handle)) return refuse("handle", fr.account.signUp.errors.handle);
    if (isReservedHandle(handle)) return refuse("handle", fr.account.signUp.errors.reserved);
    if (!accepted) return refuse("terms", fr.account.signUp.errors.terms);
    setSending(true);
    setError(null);
    try {
      const sent = await requestSignUp({
        email: email.trim(),
        handle: cleanHandle(handle),
        terms_version: termsVersion,
      });
      setValidForS(sent.valid_for_s);
    } catch (caught) {
      const field = caught instanceof ApiError ? caught.conflictField : null;
      if (field === "handle") refuse("handle", fr.account.signUp.errors.taken);
      else if (field === "terms_version")
        setError({ field: null, message: fr.account.signUp.errors.stale });
      else setError({ field: null, message: accountRefusal(caught) });
    } finally {
      setSending(false);
    }
  }

  // Made in the browser: without a script, the page says the form needs one.
  if (!inBrowser) return <NoScript />;
  if (validForS !== null) return <LinkSentNotice validForS={validForS} />;
  const errorId = `${id}-error`;
  const describes = (field: Field, hintId?: string) =>
    [hintId, error?.field === field ? errorId : undefined].filter(Boolean).join(" ") || undefined;
  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-6">
      <div className="flex flex-col gap-1">
        <label htmlFor={controls.email} className="font-medium">
          {fr.account.emailLabel}
        </label>
        <p id={`${id}-email-hint`} className={muted}>
          {fr.account.signUp.emailHint}
        </p>
        <input
          id={controls.email}
          type="email"
          className={control}
          autoComplete="email"
          maxLength={EMAIL_MAX_CHARS}
          required
          aria-describedby={describes("email", `${id}-email-hint`)}
          aria-invalid={error?.field === "email" || undefined}
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={controls.handle} className="font-medium">
          {fr.account.signUp.handleLabel}
        </label>
        <p id={`${id}-handle-hint`} className={muted}>
          {fr.account.signUp.handleHint}
        </p>
        <input
          id={controls.handle}
          type="text"
          className={control}
          autoComplete="username"
          autoCapitalize="none"
          spellCheck={false}
          maxLength={HANDLE_MAX_CHARS + 4}
          required
          aria-describedby={describes("handle", `${id}-handle-hint`)}
          aria-invalid={error?.field === "handle" || undefined}
          value={handle}
          onChange={(event) => setHandle(event.target.value)}
        />
      </div>
      <div className="flex flex-col gap-1">
        <label className="flex items-start gap-2">
          <input
            id={controls.terms}
            type="checkbox"
            className="mt-1"
            required
            aria-describedby={describes("terms")}
            aria-invalid={error?.field === "terms" || undefined}
            checked={accepted}
            onChange={(event) => setAccepted(event.target.checked)}
          />
          {fr.account.signUp.terms}
        </label>
        <ul className="flex list-none flex-col gap-1 pl-6 text-sm">
          <li>
            <Link href="/cgu" className={link}>
              {fr.account.signUp.termsLink}
            </Link>
          </li>
          <li>
            <Link href="/confidentialite#compte" className={link}>
              {fr.account.privacy}
            </Link>
          </li>
        </ul>
      </div>
      {error !== null && (
        <p id={errorId} role="alert" className="font-medium">
          {error.message}
        </p>
      )}
      <div>
        <button type="submit" className={button} aria-disabled={sending}>
          {sending ? fr.account.sending : fr.account.signUp.submit}
        </button>
      </div>
    </form>
  );
}
