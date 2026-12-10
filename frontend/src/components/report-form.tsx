"use client";

import Link from "next/link";
import { useId, useState, type FormEvent } from "react";
import { fr } from "@/i18n/fr";
import { sendReport, type Receipt, type Report, type ReportCategory } from "@/lib/paroles";
import {
  addressId,
  EMAIL_MAX_CHARS,
  focusControl,
  NAME_MAX_CHARS,
  NoScript,
  NoTarget,
  Receipted,
  refusal,
  useAddressQuery,
} from "@/components/intake";
import { button, control, link, muted } from "@/components/styles";

// The bounds of an explanation in the API (domain/moderation.py); the API has the last word.
const EXPLANATION_MIN_CHARS = 20;
const EXPLANATION_MAX_CHARS = 5000;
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

type Target = Pick<Report, "target_type" | "target_id">;
type Field = "category" | "explanation" | "name" | "email" | "goodFaith" | null;

/** What the address names: `?passage=<id>` (a search result) or `?parole=<id>` (a statement). */
function readTarget(query: URLSearchParams): Target | null {
  const passage = addressId(query, "passage");
  if (passage !== null) return { target_type: "passage", target_id: passage };
  const statement = addressId(query, "parole");
  return statement === null ? null : { target_type: "statement", target_id: statement };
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

  // The control each refusal is about takes the keyboard.
  const controls: Record<Exclude<Field, null>, string> = {
    category: `${id}-category`,
    explanation: `${id}-explanation`,
    name: `${id}-name`,
    email: `${id}-email`,
    goodFaith: `${id}-good-faith`,
  };
  function refuse(field: Exclude<Field, null>, message: string): void {
    setError({ field, message });
    focusControl(controls[field]);
  }
  function choose(chosen: ReportCategory | null): void {
    setCategory(chosen);
    // A refusal about the motif, or about who reports, was about the motif that just changed.
    if (error?.field === "category" || error?.field === "name" || error?.field === "email") {
      setError(null);
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (sending) return;
    const text = explanation.trim();
    if (category === null) {
      refuse("category", fr.report.errors.category);
      return;
    }
    if (text.length < EXPLANATION_MIN_CHARS || text.length > EXPLANATION_MAX_CHARS) {
      refuse(
        "explanation",
        fr.report.errors.explanation(EXPLANATION_MIN_CHARS, EXPLANATION_MAX_CHARS),
      );
      return;
    }
    if (IDENTITY_REQUIRED.has(category) && (name.trim() === "" || email.trim() === "")) {
      refuse(name.trim() === "" ? "name" : "email", fr.report.errors.identity);
      return;
    }
    if (!goodFaith) {
      refuse("goodFaith", fr.report.errors.goodFaith);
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
      setError({ field: null, message: refusal(caught, fr.report.errors) });
    } finally {
      setSending(false);
    }
  }

  if (receipt !== null) {
    const acknowledgment = receipt.acknowledged
      ? fr.report.acknowledged
      : email.trim() !== ""
        ? fr.report.acknowledgedLater
        : fr.report.keepReference;
    return <Receipted receipt={receipt} sent={fr.report.sent} acknowledgment={acknowledgment} />;
  }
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
      <p className={muted}>{fr.report.required}</p>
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
          onChange={(event) => choose((event.target.value as ReportCategory) || null)}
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
        {category === null
          ? fr.report.identityHint.unknown
          : identityRequired
            ? fr.report.identityHint.required
            : fr.report.identityHint.optional}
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
          id={`${id}-good-faith`}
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
  const query = useAddressQuery();
  // On the server the address is not known yet: the form waits for the browser to read it.
  if (query === null) return <NoScript />;
  const target = readTarget(query);
  // One notice per content: Next keeps this page, hidden, when the reader leaves it, and shows
  // it again for another address. Neither a receipt nor a draft goes from a content to the next.
  if (target !== null) {
    return <Notice key={`${target.target_type}:${target.target_id}`} target={target} />;
  }
  return <NoTarget text={fr.report.noTarget} start={fr.report.start} />;
}
