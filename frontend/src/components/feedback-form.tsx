"use client";

import { useId, useState, type FormEvent } from "react";
import { fr } from "@/i18n/fr";
import { ApiError, sendStanceFeedback, type ClaimPassage, type StanceLabel } from "@/lib/paroles";
import { button, control, muted, quietButton } from "@/components/styles";

// The longest comment the API stores (domain/feedback.py).
const COMMENT_MAX_CHARS = 500;
const LABELS: StanceLabel[] = ["supports", "contradicts", "nuanced", "off_topic"];

function refusal(error: unknown): string {
  const status = error instanceof ApiError ? error.status : null;
  if (status === 429) return fr.feedback.errors.full;
  if (status === 404 || status === 409) return fr.feedback.errors.gone;
  if (status === 422) return fr.feedback.errors.invalid;
  return fr.feedback.errors.other;
}

/**
 * "Ce classement me semble faux": the reader suggests another label for a passage of the
 * search, with an optional comment. Sent once; nothing about the reader is sent with it.
 */
export function FeedbackForm({ queryId, passage }: { queryId: string; passage: ClaimPassage }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [suggested, setSuggested] = useState<StanceLabel | null>(null);
  const [comment, setComment] = useState("");
  const [sending, setSending] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (suggested === null) {
      setError(fr.feedback.errors.choose);
      return;
    }
    setSending(true);
    setError(null);
    try {
      await sendStanceFeedback({
        query_id: queryId,
        passage_id: passage.passage_id,
        suggested_label: suggested,
        comment,
      });
      setSent(true);
    } catch (caught) {
      setError(refusal(caught));
    } finally {
      setSending(false);
    }
  }

  if (sent) {
    return (
      <p role="status" className="order-last w-full text-sm">
        {fr.feedback.sent}
      </p>
    );
  }
  if (!open) {
    return (
      <button
        type="button"
        className={quietButton}
        aria-label={fr.feedback.openLabel(passage.rank)}
        onClick={() => setOpen(true)}
      >
        {fr.feedback.open}
      </button>
    );
  }
  return (
    <form onSubmit={submit} noValidate className="order-last flex w-full flex-col gap-3">
      <div role="radiogroup" aria-labelledby={`${id}-legend`} className="flex flex-col gap-1">
        <p id={`${id}-legend`} className="font-medium">
          {fr.feedback.legend}
        </p>
        {LABELS.filter((label) => label !== passage.label).map((label) => (
          <label key={label} className="flex items-center gap-2">
            <input
              type="radio"
              name={`${id}-label`}
              value={label}
              checked={suggested === label}
              onChange={() => setSuggested(label)}
            />
            {fr.feedback.labels[label]}
          </label>
        ))}
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-comment`} className="font-medium">
          {fr.feedback.commentLabel}
        </label>
        <textarea
          id={`${id}-comment`}
          className={control}
          rows={3}
          maxLength={COMMENT_MAX_CHARS}
          aria-describedby={`${id}-hint`}
          value={comment}
          onChange={(event) => setComment(event.target.value)}
        />
        <p id={`${id}-hint`} className={muted}>
          {fr.feedback.commentHint(COMMENT_MAX_CHARS)}
        </p>
      </div>
      {error !== null && <p role="alert">{error}</p>}
      <div className="flex gap-2">
        <button type="submit" className={button} disabled={sending}>
          {sending ? fr.feedback.sending : fr.feedback.submit}
        </button>
        <button type="button" className={quietButton} onClick={() => setOpen(false)}>
          {fr.feedback.cancel}
        </button>
      </div>
    </form>
  );
}
