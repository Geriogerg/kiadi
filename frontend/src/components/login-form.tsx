"use client";

import Link from "next/link";
import { useId, useState, type FormEvent } from "react";
import { fr } from "@/i18n/fr";
import { ApiError, requestLoginLink } from "@/lib/paroles";
import {
  accountRefusal,
  EMAIL_MAX_CHARS,
  isAccountEmail,
  LinkSentNotice,
} from "@/components/account-common";
import { focusControl, NoScript, useInBrowser } from "@/components/intake";
import { button, control, link } from "@/components/styles";

/** "Se connecter": a sign-in link is mailed to the address of the account, if it has one. */
export function LoginForm() {
  const id = useId();
  const inBrowser = useInBrowser();
  const [email, setEmail] = useState("");
  const [sending, setSending] = useState(false);
  const [validForS, setValidForS] = useState<number | null>(null);
  const [error, setError] = useState<{ onEmail: boolean; message: string } | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (sending) return;
    if (!isAccountEmail(email)) {
      setError({ onEmail: true, message: fr.account.errors.email });
      focusControl(`${id}-email`);
      return;
    }
    setSending(true);
    setError(null);
    try {
      setValidForS((await requestLoginLink(email.trim())).valid_for_s);
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 422) {
        // The form has one field: what the API refuses is the address.
        setError({ onEmail: true, message: fr.account.login.invalid });
        focusControl(`${id}-email`);
      } else {
        setError({ onEmail: false, message: accountRefusal(caught) });
      }
    } finally {
      setSending(false);
    }
  }

  // Made in the browser: without a script, the page says the form needs one.
  if (!inBrowser) return <NoScript />;
  if (validForS !== null) return <LinkSentNotice validForS={validForS} />;
  const errorId = `${id}-error`;
  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-6">
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-email`} className="font-medium">
          {fr.account.emailLabel}
        </label>
        <input
          id={`${id}-email`}
          type="email"
          className={control}
          autoComplete="email"
          maxLength={EMAIL_MAX_CHARS}
          required
          aria-describedby={error?.onEmail ? errorId : undefined}
          aria-invalid={error?.onEmail || undefined}
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
      </div>
      {error !== null && (
        <p id={errorId} role="alert" className="font-medium">
          {error.message}
        </p>
      )}
      <div>
        <button type="submit" className={button} aria-disabled={sending}>
          {sending ? fr.account.sending : fr.account.login.submit}
        </button>
      </div>
      <p>
        <Link href="/inscription" className={link}>
          {fr.account.login.signUpInstead}
        </Link>
      </p>
    </form>
  );
}
