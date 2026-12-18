"use client";

// "Proposer une personne" (roadmap S24, ADR-0035): a public figure the site does not show yet.
// Nothing is shown on the site before a moderator accepts it (S25); a person the site already
// shows is answered with their page.
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { fr } from "@/i18n/fr";
import { refusalOf } from "@/lib/contributions";
import { acceptTerms, ApiError, proposePerson } from "@/lib/paroles";
import { setSession } from "@/lib/session";
import { asksForTerms, notTaken, SignedInOnly, TermsBox } from "@/components/contribution-common";
import { focusControl } from "@/components/intake";
import { button, control, link, muted } from "@/components/styles";

const { personForm: form, wizard } = fr.contribution;
// The bounds of the API (domain/person_proposal.py); the API has the last word.
const NAME_MAX_CHARS = 200;
const ROLE_MAX_CHARS = 500;
const QID = /^Q[1-9][0-9]*$/;

type Field = "name" | "role" | "url" | "qid" | "terms";
// The fields the API names (`source.url`), as the form shows them.
const FIELD_OF: Record<string, Field> = {
  name: "name",
  public_role: "role",
  source: "url",
  "source.url": "url",
  wikidata_qid: "qid",
};

type Failure = { field: Field | null; message: string; known?: string };

function Form({ termsVersion }: { termsVersion: string }) {
  const id = useId();
  const router = useRouter();
  const [name, setName] = useState("");
  const [role, setRole] = useState("");
  const [url, setUrl] = useState("");
  const [qid, setQid] = useState("");
  const [needTerms, setNeedTerms] = useState(false);
  const [accepted, setAccepted] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<Failure | null>(null);
  const focusNext = useRef<string | null>(null);
  const controls: Record<Field, string> = {
    name: `${id}-name`,
    role: `${id}-role`,
    url: `${id}-url`,
    qid: `${id}-qid`,
    terms: `${id}-terms`,
  };
  const errorId = `${id}-error`;

  useEffect(() => {
    if (focusNext.current === null) return;
    focusControl(focusNext.current);
    focusNext.current = null;
  });

  function refuse(failure: Failure): void {
    setError(failure);
    if (failure.field !== null) focusNext.current = controls[failure.field];
  }

  function lacking(): Failure | null {
    if (name.trim() === "") return { field: "name", message: form.errors.name };
    if (role.trim() === "") return { field: "role", message: form.errors.role };
    if (url.trim() === "") return { field: "url", message: form.errors.url };
    const typed = qid.trim().toUpperCase();
    if (typed !== "" && !QID.test(typed)) return { field: "qid", message: form.errors.qid };
    return null;
  }

  function failed(caught: unknown): void {
    const refused = refusalOf(caught);
    if (refused !== null) {
      refuse({ field: FIELD_OF[refused.field] ?? null, message: refused.message });
    } else if (caught instanceof ApiError && caught.status === 401) {
      setSession(null);
    } else if (asksForTerms(caught)) {
      setNeedTerms(true);
      setError(null);
      focusNext.current = `${id}-terms-title`;
    } else if (caught instanceof ApiError && caught.existingId !== null) {
      refuse({ field: "qid", message: form.known, known: caught.existingId });
    } else {
      refuse({ field: null, message: notTaken(caught) });
    }
  }

  async function submit(event: FormEvent): Promise<void> {
    event.preventDefault();
    if (sending) return;
    const missing = lacking();
    if (missing !== null) {
      refuse(missing);
      return;
    }
    if (needTerms && !accepted) {
      refuse({ field: "terms", message: wizard.terms.required });
      return;
    }
    setSending(true);
    setError(null);
    try {
      if (needTerms) {
        try {
          await acceptTerms(termsVersion);
        } catch (caught) {
          if (caught instanceof ApiError && caught.status === 409) {
            refuse({ field: "terms", message: wizard.terms.stale });
            setSending(false);
            return;
          }
          throw caught;
        }
        setNeedTerms(false);
      }
      const typedQid = qid.trim().toUpperCase();
      const stored = await proposePerson({
        name: name.trim(),
        public_role: role.trim(),
        source: { url: url.trim() },
        wikidata_qid: typedQid === "" ? null : typedQid,
      });
      // The button stays off while the next page opens: a second press would send it again.
      router.push(`/compte/contributions/${stored.id}`);
    } catch (caught) {
      failed(caught);
      setSending(false);
    }
  }

  const errorOn = (field: Field) => error?.field === field;
  const describes = (field: Field, hint?: string) =>
    [hint, errorOn(field) ? errorId : undefined].filter(Boolean).join(" ") || undefined;
  const fieldError = (field: Field) =>
    errorOn(field) &&
    error !== null && (
      <p id={errorId} role="alert" className="font-medium">
        {error.message}
        {error.known !== undefined && (
          <>
            {" "}
            <Link href={`/personne/${error.known}`} className={link}>
              {form.knownLink}
            </Link>
          </>
        )}
      </p>
    );

  return (
    <form onSubmit={(event) => void submit(event)} noValidate className="flex flex-col gap-6">
      <p className={muted}>{form.required}</p>
      <div className="flex flex-col gap-1">
        <label htmlFor={controls.name} className="font-medium">
          {form.nameLabel}
        </label>
        <input
          id={controls.name}
          type="text"
          autoComplete="off"
          maxLength={NAME_MAX_CHARS}
          className={control}
          aria-describedby={describes("name")}
          aria-invalid={errorOn("name") || undefined}
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
        {fieldError("name")}
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={controls.role} className="font-medium">
          {form.roleLabel}
        </label>
        <p id={`${id}-role-hint`} className={muted}>
          {form.roleHint}
        </p>
        <textarea
          id={controls.role}
          rows={3}
          maxLength={ROLE_MAX_CHARS}
          className={control}
          aria-describedby={describes("role", `${id}-role-hint`)}
          aria-invalid={errorOn("role") || undefined}
          value={role}
          onChange={(event) => setRole(event.target.value)}
        />
        {fieldError("role")}
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={controls.url} className="font-medium">
          {form.urlLabel}
        </label>
        <p id={`${id}-url-hint`} className={muted}>
          {form.urlHint}
        </p>
        <input
          id={controls.url}
          type="url"
          inputMode="url"
          autoComplete="off"
          spellCheck={false}
          className={control}
          aria-describedby={describes("url", `${id}-url-hint`)}
          aria-invalid={errorOn("url") || undefined}
          value={url}
          onChange={(event) => setUrl(event.target.value)}
        />
        {fieldError("url")}
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={controls.qid} className="font-medium">
          {form.qidLabel}
        </label>
        <p id={`${id}-qid-hint`} className={muted}>
          {form.qidHint}
        </p>
        <input
          id={controls.qid}
          type="text"
          autoComplete="off"
          autoCapitalize="characters"
          spellCheck={false}
          className={`${control} w-48`}
          aria-describedby={describes("qid", `${id}-qid-hint`)}
          aria-invalid={errorOn("qid") || undefined}
          value={qid}
          onChange={(event) => setQid(event.target.value)}
        />
        {fieldError("qid")}
      </div>
      {needTerms && (
        <TermsBox
          titleId={`${id}-terms-title`}
          level={2}
          checkboxId={controls.terms}
          accepted={accepted}
          onChange={setAccepted}
          error={
            errorOn("terms") && error !== null ? { id: errorId, message: error.message } : null
          }
        />
      )}
      {error !== null && error.field === null && (
        <p id={errorId} role="alert" className="font-medium">
          {error.message}
        </p>
      )}
      <div>
        <button type="submit" className={button} aria-disabled={sending}>
          {sending ? form.sending : form.submit}
        </button>
      </div>
    </form>
  );
}

/** Propose a person; `termsVersion` is the version of the CGU of this build. */
export function PersonProposalForm({ termsVersion }: { termsVersion: string }) {
  return (
    <SignedInOnly signedOut={form.signedOut}>
      <Form termsVersion={termsVersion} />
    </SignedInOnly>
  );
}
