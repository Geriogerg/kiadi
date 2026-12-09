"use client";

import Link from "next/link";
import { useId, useState, useSyncExternalStore, type FormEvent } from "react";
import { fr } from "@/i18n/fr";
import {
  ApiError,
  sendReport,
  type Receipt,
  type Report,
  type ReportCategory,
} from "@/lib/paroles";
import { button, control, link, muted } from "@/components/styles";

// The bounds of an explanation in the API (domain/moderation.py); the API has the last word.
const EXPLANATION_MIN_CHARS = 20;
const EXPLANATION_MAX_CHARS = 5000;
const NAME_MAX_CHARS = 200;
const EMAIL_MAX_CHARS = 254;
// Every category of the contract has its label: a missing one fails the build.
const LABELS: Record<ReportCategory, string> = fr.report.categories;
const CATEGORIES = Object.keys(LABELS) as ReportCategory[];
// A notice of illegal content names who sends it (domain/moderation.py, IDENTITY_REQUIRED).
const IDENTITY_REQUIRED: ReadonlySet<ReportCategory> = new Set([
  "defamation",
  "privacy",
  "private_person",
  "copyright",
  "fake_or_deepfake",
  "other_illegal",
]);
const ID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

type Target = Pick<Report, "target_type" | "target_id">;
type Field = "category" | "explanation" | "name" | "email" | "goodFaith" | null;

/** What the address names: `?passage=<id>` (a search result) or `?parole=<id>` (a statement). */
function readTarget(search: string): Target | null {
  const query = new URLSearchParams(search);
  const passage = query.get("passage");
  if (passage !== null && ID.test(passage)) return { target_type: "passage", target_id: passage };
  const statement = query.get("parole");
  if (statement !== null && ID.test(statement)) {
    return { target_type: "statement", target_id: statement };
  }
  return null;
}

function refusal(error: unknown): string {
  const status = error instanceof ApiError ? error.status : null;
  if (status === 422) return fr.report.errors.invalid;
  if (status === 404) return fr.report.errors.gone;
  if (status === 429) {
    const wait = error instanceof ApiError ? error.retryAfterS : null;
    return fr.report.errors.limited(Math.ceil((wait ?? 60) / 60));
  }
  if (status === 503) return fr.report.errors.unavailable;
  return fr.report.errors.other;
}

function onAddressChange(changed: () => void): () => void {
  window.addEventListener("popstate", changed);
  return () => window.removeEventListener("popstate", changed);
}

function Receipted({ receipt, withEmail }: { receipt: Receipt; withEmail: boolean }) {
  return (
    <div role="status" className="flex flex-col gap-2">
      <p>{fr.report.sent}</p>
      <p>
        {fr.report.reference}
        {fr.colon}
        <code className="[overflow-wrap:anywhere]">{receipt.reference}</code>
      </p>
      <p>
        {receipt.acknowledged
          ? fr.report.acknowledged
          : withEmail
            ? fr.report.acknowledgedLater
            : fr.report.keepReference}
      </p>
    </div>
  );
}

function Notice({ target }: { target: Target }) {
  const id = useId();
  const [category, setCategory] = useState<ReportCategory | null>(null);
  const [explanation, setExplanation] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [goodFaith, setGoodFaith] = useState(false);
  const [sending, setSending] = useState(false);
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [error, setError] = useState<{ field: Field; message: string } | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (sending) return;
    const text = explanation.trim();
    if (category === null) {
      setError({ field: "category", message: fr.report.errors.category });
      return;
    }
    if (text.length < EXPLANATION_MIN_CHARS || text.length > EXPLANATION_MAX_CHARS) {
      setError({
        field: "explanation",
        message: fr.report.errors.explanation(EXPLANATION_MIN_CHARS, EXPLANATION_MAX_CHARS),
      });
      return;
    }
    if (IDENTITY_REQUIRED.has(category) && (name.trim() === "" || email.trim() === "")) {
      setError({
        field: name.trim() === "" ? "name" : "email",
        message: fr.report.errors.identity,
      });
      return;
    }
    if (!goodFaith) {
      setError({ field: "goodFaith", message: fr.report.errors.goodFaith });
      return;
    }
    setSending(true);
    setError(null);
    try {
      setReceipt(
        await sendReport({
          ...target,
          category,
          explanation: text,
          reporter_name: name,
          reporter_email: email,
          good_faith: true,
        }),
      );
    } catch (caught) {
      setError({ field: null, message: refusal(caught) });
    } finally {
      setSending(false);
    }
  }

  if (receipt !== null) return <Receipted receipt={receipt} withEmail={email.trim() !== ""} />;
  const identityRequired = category !== null && IDENTITY_REQUIRED.has(category);
  const errorId = `${id}-error`;
  const describes = (field: Field, hintId: string) =>
    error?.field === field ? `${hintId} ${errorId}` : hintId;
  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-6">
      <p>
        {fr.report.target[target.target_type]}
        {target.target_type === "statement" && (
          <>
            {" "}
            <Link href={`/parole/${target.target_id}`} className={link}>
              {fr.report.targetLink}
            </Link>
          </>
        )}
      </p>
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-category`} className="font-medium">
          {fr.report.categoryLabel}
        </label>
        <select
          id={`${id}-category`}
          className={control}
          required
          aria-describedby={error?.field === "category" ? errorId : undefined}
          aria-invalid={error?.field === "category" || undefined}
          value={category ?? ""}
          onChange={(event) => setCategory((event.target.value as ReportCategory) || null)}
        >
          <option value="">{fr.report.categoryChoose}</option>
          {CATEGORIES.map((item) => (
            <option key={item} value={item}>
              {LABELS[item]}
            </option>
          ))}
        </select>
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-explanation`} className="font-medium">
          {fr.report.explanationLabel}
        </label>
        <p id={`${id}-explanation-hint`} className={muted}>
          {fr.report.explanationHint(EXPLANATION_MIN_CHARS, EXPLANATION_MAX_CHARS)}
        </p>
        <textarea
          id={`${id}-explanation`}
          className={control}
          rows={6}
          maxLength={EXPLANATION_MAX_CHARS}
          required
          aria-describedby={describes("explanation", `${id}-explanation-hint`)}
          aria-invalid={error?.field === "explanation" || undefined}
          value={explanation}
          onChange={(event) => setExplanation(event.target.value)}
        />
      </div>
      <p id={`${id}-identity-hint`} className={muted}>
        {identityRequired ? fr.report.identityHint.required : fr.report.identityHint.optional}
      </p>
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-name`} className="font-medium">
          {fr.report.nameLabel}
        </label>
        <input
          id={`${id}-name`}
          type="text"
          className={control}
          autoComplete="name"
          maxLength={NAME_MAX_CHARS}
          required={identityRequired}
          aria-describedby={describes("name", `${id}-identity-hint`)}
          aria-invalid={error?.field === "name" || undefined}
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-email`} className="font-medium">
          {fr.report.emailLabel}
        </label>
        <input
          id={`${id}-email`}
          type="email"
          className={control}
          autoComplete="email"
          maxLength={EMAIL_MAX_CHARS}
          required={identityRequired}
          aria-describedby={describes("email", `${id}-identity-hint`)}
          aria-invalid={error?.field === "email" || undefined}
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
      </div>
      <label className="flex items-start gap-2">
        <input
          type="checkbox"
          className="mt-1"
          required
          aria-describedby={error?.field === "goodFaith" ? errorId : undefined}
          aria-invalid={error?.field === "goodFaith" || undefined}
          checked={goodFaith}
          onChange={(event) => setGoodFaith(event.target.checked)}
        />
        {fr.report.goodFaith}
      </label>
      {error !== null && (
        <p id={errorId} role="alert" className="font-medium">
          {error.message}
        </p>
      )}
      <div>
        <button type="submit" className={button} aria-disabled={sending}>
          {sending ? fr.report.sending : fr.report.submit}
        </button>
      </div>
    </form>
  );
}

/**
 * "Signaler": the reader tells what is wrong with a statement or one of its passages, named by
 * the address of the page. Sent once; the answer is the reference of the notice.
 */
export function ReportForm() {
  // Read from the address in the browser: the page itself stays static.
  const search = useSyncExternalStore(
    onAddressChange,
    () => window.location.search,
    () => null,
  );
  // On the server the address is not known yet: nothing is shown until the browser reads it.
  if (search === null) return null;
  const target = readTarget(search);
  if (target !== null) return <Notice target={target} />;
  return (
    <>
      <p>{fr.report.noTarget}</p>
      <p>
        <Link href="/recherche" className={link}>
          {fr.report.start}
        </Link>
      </p>
    </>
  );
}
