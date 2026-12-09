"use client";

import Link from "next/link";
import { useId, useState, useSyncExternalStore, type FormEvent } from "react";
import { fr } from "@/i18n/fr";
import { sendReport, type Receipt, type Report, type ReportCategory } from "@/lib/paroles";
import { button, control, link, muted } from "@/components/styles";

// The bounds of an explanation in the API (domain/moderation.py); the API has the last word.
const EXPLANATION_MIN_CHARS = 20;
const EXPLANATION_MAX_CHARS = 5000;
const NAME_MAX_CHARS = 200;
const EMAIL_MAX_CHARS = 254;
const CATEGORIES = Object.keys(fr.report.categories) as ReportCategory[];
const ID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

type Target = Pick<Report, "target_type" | "target_id">;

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

/**
 * "Signaler": the reader tells what is wrong with a statement or one of its passages, named by
 * the address of the page. Sent once; the answer is the reference of the notice.
 */
export function ReportForm() {
  const id = useId();
  // Read from the address in the browser: the page itself stays static.
  const search = useSyncExternalStore(
    onAddressChange,
    () => window.location.search,
    () => null,
  );
  const [category, setCategory] = useState<ReportCategory | null>(null);
  const [explanation, setExplanation] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [goodFaith, setGoodFaith] = useState(false);
  const [sending, setSending] = useState(false);
  const [receipt, setReceipt] = useState<Receipt | null>(null);

  const target = search === null ? null : readTarget(search);
  if (target === null) return null;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (sending || target === null || category === null) return;
    setSending(true);
    try {
      setReceipt(
        await sendReport({
          ...target,
          category,
          explanation: explanation.trim(),
          reporter_name: name,
          reporter_email: email,
          good_faith: goodFaith,
        }),
      );
    } finally {
      setSending(false);
    }
  }

  if (receipt !== null) return <Receipted receipt={receipt} withEmail={email.trim() !== ""} />;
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
          value={category ?? ""}
          onChange={(event) => setCategory((event.target.value as ReportCategory) || null)}
        >
          <option value="">{fr.report.categoryChoose}</option>
          {CATEGORIES.map((item) => (
            <option key={item} value={item}>
              {fr.report.categories[item]}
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
          aria-describedby={`${id}-explanation-hint`}
          value={explanation}
          onChange={(event) => setExplanation(event.target.value)}
        />
      </div>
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
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
      </div>
      <label className="flex items-start gap-2">
        <input
          type="checkbox"
          className="mt-1"
          checked={goodFaith}
          onChange={(event) => setGoodFaith(event.target.checked)}
        />
        {fr.report.goodFaith}
      </label>
      <div>
        <button type="submit" className={button} aria-disabled={sending}>
          {sending ? fr.report.sending : fr.report.submit}
        </button>
      </div>
    </form>
  );
}
