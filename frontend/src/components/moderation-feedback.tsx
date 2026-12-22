"use client";

// Readers' feedback on stance labels (S25c, ADR-0036): each read with the label it disagrees
// with and the method that gave it, the passage and who spoke, and the hypothesis while a search
// of it is stored; reviewed once, kept for the evaluation or dismissed (its comment is erased).
// The kept ones are listed on demand. Read with the session cookie of a moderator: the page
// itself is static.
import Link from "next/link";
import { useCallback, useState } from "react";
import { fr } from "@/i18n/fr";
import { formatDay } from "@/lib/format";
import { moderationFailure, type ModerationFailure } from "@/lib/moderation";
import {
  ApiError,
  listFeedback,
  reviewFeedback,
  type FeedbackCase,
  type FeedbackOutcome,
  type FeedbackQueue,
} from "@/lib/paroles";
import { setSession } from "@/lib/session";
import { NoScript, useInBrowser } from "@/components/intake";
import { ModerationList } from "@/components/moderation-lists";
import { ModerationRefused } from "@/components/moderation-refused";
import { button, link, muted, panel, quietButton } from "@/components/styles";

const texts = fr.moderation.feedback;
const LABELS = fr.feedback.labels;
const VISIBILITIES = fr.moderation.visibilities;

type View = "waiting" | "kept";

function waiting(cursor?: string | null): Promise<FeedbackQueue> {
  return listFeedback(null, cursor);
}

function kept(cursor?: string | null): Promise<FeedbackQueue> {
  return listFeedback("kept", cursor);
}

function Review({ review }: { review: NonNullable<FeedbackCase["review"]> }) {
  return (
    <>
      <strong className="font-medium">{texts.outcomes[review.outcome]}</strong>
      {fr.separator}
      {texts.reviewedOn(formatDay(review.reviewed_at))}
    </>
  );
}

function FeedbackEntry({
  item,
  onRefused,
}: {
  item: FeedbackCase;
  onRefused: (failure: ModerationFailure) => void;
}) {
  const [review, setReview] = useState(item.review);
  const [comment, setComment] = useState(item.comment);
  const [sending, setSending] = useState<FeedbackOutcome | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { passage, method } = item;

  async function send(outcome: FeedbackOutcome): Promise<void> {
    if (sending !== null) return;
    setSending(outcome);
    setError(null);
    try {
      const done = await reviewFeedback(item.id, outcome);
      setReview({ outcome: done.outcome, reviewed_at: done.reviewed_at });
      if (done.outcome === "dismissed") setComment(null);
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 409) setError(texts.already);
      else if (caught instanceof ApiError && caught.status === 404) setError(texts.gone);
      else {
        const failure = moderationFailure(caught, texts.failed);
        if (failure.kind === "signed-out" || failure.kind === "forbidden") onRefused(failure);
        else setError(failure.kind === "failed" ? failure.message : texts.failed);
      }
    } finally {
      setSending(null);
    }
  }

  return (
    <li className={`${panel} flex flex-col gap-3`}>
      <p className="font-medium">{texts.of(item.person_name)}</p>
      <blockquote
        lang={passage.language}
        className="border-l-4 border-border pl-3 whitespace-pre-line [overflow-wrap:anywhere]"
      >
        {passage.text}
      </blockquote>
      {passage.visibility === "public" ? (
        <p>
          <Link href={`/parole/${passage.statement_id}`} className={link}>
            {texts.seeStatement}
          </Link>
        </p>
      ) : (
        <p className={muted}>
          {texts.visibility} {VISIBILITIES[passage.visibility]}
        </p>
      )}
      <dl className="grid gap-1 sm:grid-cols-[auto_1fr] sm:gap-x-3">
        <dt className="font-medium">{texts.hypothesis}</dt>
        <dd className="[overflow-wrap:anywhere]">{item.hypothesis ?? texts.noHypothesis}</dd>
        <dt className="font-medium">{texts.shown}</dt>
        <dd>
          {LABELS[item.shown]}{" "}
          <span className={muted}>
            {texts.method(method.engine, method.engine_version, method.prompt_version)}
          </span>
        </dd>
        <dt className="font-medium">{texts.suggested}</dt>
        <dd>{item.suggested === null ? texts.noSuggestion : LABELS[item.suggested]}</dd>
        <dt className="font-medium">{texts.comment}</dt>
        <dd className="whitespace-pre-line [overflow-wrap:anywhere]">
          {comment ?? texts.noComment}
        </dd>
      </dl>
      <p className={muted}>{texts.sentOn(formatDay(item.created_at))}</p>
      <p aria-live="polite">{review !== null && <Review review={review} />}</p>
      {error !== null && (
        <p role="alert" className="font-medium">
          {error}
        </p>
      )}
      {review === null && (
        <div className="flex flex-wrap gap-4">
          <button
            type="button"
            className={button}
            aria-disabled={sending !== null}
            onClick={() => void send("kept")}
          >
            {sending === "kept" ? texts.sending : texts.keep}
          </button>
          <button
            type="button"
            className={quietButton}
            aria-disabled={sending !== null}
            onClick={() => void send("dismissed")}
          >
            {sending === "dismissed" ? texts.sending : texts.dismiss}
          </button>
        </div>
      )}
    </li>
  );
}

export function ModerationFeedback() {
  const inBrowser = useInBrowser();
  const [view, setView] = useState<View>("waiting");
  const [refusal, setRefusal] = useState<ModerationFailure | null>(null);

  const refused = useCallback((failure: ModerationFailure): void => {
    if (failure.kind === "signed-out") setSession(null);
    setRefusal(failure);
  }, []);

  if (!inBrowser) return <NoScript />;
  if (refusal !== null) return <ModerationRefused failure={refusal} />;
  const keptView = view === "kept";
  return (
    <div className="flex flex-col gap-6">
      <div role="group" aria-label={texts.views} className="flex flex-wrap gap-2">
        {(["waiting", "kept"] as const).map((each) => (
          <button
            key={each}
            type="button"
            className={quietButton}
            aria-pressed={view === each}
            onClick={() => setView(each)}
          >
            {texts[each]}
          </button>
        ))}
      </div>
      <ModerationList<FeedbackCase, FeedbackQueue>
        key={view}
        title={keptView ? texts.keptTitle : texts.waitingTitle}
        intro={keptView ? texts.keptIntro : texts.intro}
        loading={texts.loading}
        error={texts.error}
        empty={keptView ? texts.keptEmpty : texts.empty}
        load={keptView ? kept : waiting}
        onRefused={refused}
        render={(item) => <FeedbackEntry item={item} onRefused={refused} />}
      />
    </div>
  );
}
