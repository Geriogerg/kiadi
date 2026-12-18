"use client";

// What the two forms of a proposal share (roadmap S24): the reader must be signed in, the CGU
// of this build may have to be accepted again, and a proposal not taken is said the same way.
import Link from "next/link";
import { useEffect, type ReactNode } from "react";
import { fr } from "@/i18n/fr";
import { ApiError } from "@/lib/paroles";
import { refreshSession, useSession } from "@/lib/session";
import { NoScript, useInBrowser } from "@/components/intake";
import { link, muted, panel } from "@/components/styles";

const { wizard } = fr.contribution;

/**
 * The form once the reader is known to be signed in: the browser asks who they are (the page
 * itself is static); a reader signed out is offered to sign in or to create an account.
 */
export function SignedInOnly({ signedOut, children }: { signedOut: string; children: ReactNode }) {
  const inBrowser = useInBrowser();
  const session = useSession();
  const unknown = session.status === "unknown";
  useEffect(() => {
    if (unknown) void refreshSession();
  }, [unknown]);

  if (!inBrowser) return <NoScript />;
  if (session.status === "unknown") return <p className={muted}>{wizard.loading}</p>;
  if (session.status === "signed-in") return children;
  return (
    <div className="flex flex-col gap-4">
      <p>{signedOut}</p>
      <p className="flex flex-wrap gap-4">
        <Link href="/connexion" className={link}>
          {fr.account.nav.signIn}
        </Link>
        <Link href="/inscription" className={link}>
          {wizard.signUp}
        </Link>
      </p>
    </div>
  );
}

/** Why a proposal was not taken, when it is not a refusal of one of its fields. */
export function notTaken(error: unknown): string {
  if (!(error instanceof ApiError)) return wizard.errors.other;
  if (error.status === 429) {
    return wizard.errors.limited(Math.ceil((error.retryAfterS ?? 60) / 60));
  }
  if (error.status === 503) return wizard.errors.unavailable;
  return wizard.errors.other;
}

/** Whether the API asks for the CGU of this build before a proposal (409 `terms_version`). */
export function asksForTerms(error: unknown): boolean {
  return (
    error instanceof ApiError && error.status === 409 && error.conflictField === "terms_version"
  );
}

/**
 * The CGU to accept again: why, where to read them, and the box to tick. `titleId` takes the
 * keyboard when it appears; `error` is its refusal, read with the box.
 */
export function TermsBox({
  titleId,
  checkboxId,
  accepted,
  onChange,
  error,
}: {
  titleId: string;
  checkboxId: string;
  accepted: boolean;
  onChange: (accepted: boolean) => void;
  error: { id: string; message: string } | null;
}) {
  return (
    <section aria-labelledby={titleId} className={`${panel} flex flex-col gap-3`}>
      <h3 id={titleId} tabIndex={-1} className="font-semibold">
        {wizard.terms.title}
      </h3>
      <p>{wizard.terms.explanation}</p>
      <p>
        {/* Another tab: what was typed stays in this one. Its name says so. */}
        <Link href="/cgu#contribuer" className={link} target="_blank">
          {wizard.terms.read}
        </Link>
      </p>
      <label className="flex items-start gap-2">
        <input
          id={checkboxId}
          type="checkbox"
          className="mt-1"
          aria-describedby={error?.id}
          aria-invalid={error !== null || undefined}
          checked={accepted}
          onChange={(event) => onChange(event.target.checked)}
        />
        {wizard.terms.accept}
      </label>
      {error !== null && (
        <p id={error.id} role="alert" className="font-medium">
          {error.message}
        </p>
      )}
    </section>
  );
}
