"use client";

// S25c: the contributor contests a moderator's decision once, from the page of their
// contribution, until its last day (the API says which day); then the page follows the appeal.
import { useId, useState } from "react";
import { fr } from "@/i18n/fr";
import { formatDay, formatSpoken } from "@/lib/format";
import {
  ApiError,
  appealContribution,
  type AppealStatus,
  type Contribution,
  type ContributionAppeal,
  type ContributorDecision,
} from "@/lib/paroles";
import { button, control, muted, panel } from "@/components/styles";

/** The longest explanation the API keeps, in characters (code points, as the API counts). */
export const APPEAL_MAX_CHARS = 2000;

const texts = fr.contribution.appeal;
const STATUSES: Record<AppealStatus, string> = texts.yours.statuses;

/** Why the API refused an appeal (409), in its word. */
export type AppealRefusalWord = keyof typeof texts.refusals;

function refusalWord(error: ApiError): AppealRefusalWord | null {
  const word = error.problem?.errors?.[0]?.type;
  return word !== undefined && Object.hasOwn(texts.refusals, word)
    ? (word as AppealRefusalWord)
    : null;
}

/** What the API answered to an appeal the form could not send. */
export type AppealOutcome =
  | { kind: "sent"; contribution: Contribution }
  | { kind: "refused"; word: AppealRefusalWord }
  | { kind: "signed-out" };

/** The form to contest `decision`: offered while the API gives it a last day. */
export function AppealForm({
  contributionId,
  decision,
  onOutcome,
}: {
  contributionId: string;
  decision: ContributorDecision & { appealable_until: string };
  onOutcome: (outcome: AppealOutcome) => void;
}) {
  const id = useId();
  const [explanation, setExplanation] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const count = [...explanation.trim()].length;

  async function send(): Promise<void> {
    if (sending) return;
    const kept = explanation.trim();
    if (kept === "") return setError(texts.errors.empty);
    if ([...kept].length > APPEAL_MAX_CHARS) {
      return setError(texts.errors.tooLong(APPEAL_MAX_CHARS));
    }
    setSending(true);
    setError(null);
    try {
      const contribution = await appealContribution(contributionId, {
        decision_id: decision.id,
        explanation: kept,
      });
      onOutcome({ kind: "sent", contribution });
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 409) {
        const word = refusalWord(caught);
        if (word !== null) return onOutcome({ kind: "refused", word });
        setError(texts.errors.failed);
      } else if (caught instanceof ApiError && caught.status === 401) {
        onOutcome({ kind: "signed-out" });
      } else if (caught instanceof ApiError && caught.status === 422) {
        setError(texts.errors.invalid);
      } else {
        setError(texts.errors.failed);
      }
    } finally {
      setSending(false);
    }
  }

  return (
    <section aria-labelledby={`${id}-title`} className={`${panel} flex flex-col gap-3`}>
      <h2 id={`${id}-title`} className="text-xl font-semibold">
        {texts.title}
      </h2>
      <p>{texts.until(formatSpoken(decision.appealable_until))}</p>
      <p className={muted}>{texts.outside}</p>
      <form
        noValidate
        className="flex flex-col gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          void send();
        }}
      >
        <label htmlFor={`${id}-explanation`} className="font-medium">
          {texts.label}
        </label>
        <p id={`${id}-hint`} className={muted}>
          {texts.hint}
        </p>
        <textarea
          id={`${id}-explanation`}
          className={control}
          rows={6}
          aria-describedby={`${id}-hint ${id}-count${error === null ? "" : ` ${id}-error`}`}
          aria-invalid={error !== null || undefined}
          value={explanation}
          onChange={(event) => setExplanation(event.target.value)}
        />
        <p id={`${id}-count`} className={muted}>
          {texts.counter(count, APPEAL_MAX_CHARS)}
        </p>
        {error !== null && (
          <p id={`${id}-error`} role="alert" className="font-medium">
            {error}
          </p>
        )}
        <div>
          <button type="submit" className={button} aria-disabled={sending}>
            {sending ? texts.sending : texts.send}
          </button>
        </div>
      </form>
    </section>
  );
}

/** The contributor's appeal: what it contested, what it wrote, and where it stands. */
export function YourAppeal({ appeal }: { appeal: ContributionAppeal }) {
  const id = useId();
  return (
    <section aria-labelledby={`${id}-title`} className={`${panel} flex flex-col gap-3`}>
      <h2 id={`${id}-title`} className="text-xl font-semibold">
        {texts.yours.title}
      </h2>
      <p className="font-medium">{STATUSES[appeal.status]}</p>
      <p className="whitespace-pre-line">{appeal.explanation}</p>
      <p className={muted}>
        {texts.yours.sentOn(formatDay(appeal.created_at))}
        {appeal.decided_at !== null && ` ${texts.yours.decidedOn(formatDay(appeal.decided_at))}`}
      </p>
    </section>
  );
}
