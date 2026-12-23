"use client";

// The appeal of a hidden statement, as a moderator reads and answers it (S25c, ADR-0036): the
// statement, whatever its visibility, what its contributor wrote, and the decisions taken on
// it. The answer is final: a restore makes the statement public again, an uphold keeps it
// hidden; both carry the facts and the ground. Read with the session cookie of a moderator: the
// page is static.
import Link from "next/link";
import { useEffect, useId, useState } from "react";
import { fr } from "@/i18n/fr";
import { formatDay } from "@/lib/format";
import { moderationFailure, type ModerationFailure } from "@/lib/moderation";
import {
  answerStatementAppeal,
  ApiError,
  getStatementAppeal,
  type AppealFile,
  type AppealStatus,
  type Visibility,
} from "@/lib/paroles";
import { setSession } from "@/lib/session";
import { NoScript, useInBrowser } from "@/components/intake";
import { Decisions, ReasonFields, Section } from "@/components/moderation-parts";
import { ModerationRefused } from "@/components/moderation-refused";
import { button, link, muted, panel, quietButton } from "@/components/styles";

const { moderation } = fr;
const { statementAppeal: texts, item: decision } = moderation;
const STATUSES: Record<AppealStatus, string> = texts.statuses;
const VISIBILITIES: Record<Visibility, string> = moderation.visibilities;

/** The API's word for reasons that name who reported the statement. */
const NAMES_A_NOTIFIER = "names_a_notifier";
// S37: a line of a withdrawn batch is restored with its batch, never alone.
const BATCH_WITHDRAWN = "batch_withdrawn";

type State = { kind: "loading" } | ModerationFailure | { kind: "ready"; file: AppealFile };

type Answer = "reverse" | "uphold";

/** What the last answer sent from this page became. */
type Outcome = { kind: "reversed"; statementId: string } | { kind: "upheld" } | { kind: "closed" };

export function ModerationStatementAppeal({ appealId }: { appealId: string }) {
  const id = useId();
  const inBrowser = useInBrowser();
  const [state, setState] = useState<State>({ kind: "loading" });
  const [round, setRound] = useState(0);
  const [facts, setFacts] = useState("");
  const [ground, setGround] = useState("");
  const [sending, setSending] = useState<Answer | null>(null);
  const [error, setError] = useState<string | null>(null);
  // S37: the withdrawn batch a restore waits for, to lead to its sheet.
  const [withdrawnBatch, setWithdrawnBatch] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [stale, setStale] = useState(false);

  // Run again when the page is shown again (Next keeps it, hidden, cacheComponents), or read
  // again after an answer.
  useEffect(() => {
    const controller = new AbortController();
    getStatementAppeal(appealId, controller.signal).then(
      (file) => {
        setState({ kind: "ready", file });
        setStale(false);
      },
      (caught: unknown) => {
        if (controller.signal.aborted) return;
        const next = moderationFailure(caught, texts.error);
        if (next.kind === "signed-out") setSession(null);
        const kept = next.kind === "failed";
        setState((current) =>
          kept && current.kind === "ready" && current.file.id === appealId ? current : next,
        );
        setStale(kept);
      },
    );
    return () => controller.abort();
  }, [appealId, round]);

  function refused(caught: unknown): void {
    if (!(caught instanceof ApiError)) {
      setError(decision.failed);
    } else if (caught.status === 401) {
      setSession(null);
      setState({ kind: "signed-out" });
    } else if (caught.status === 403) {
      setState({ kind: "forbidden" });
    } else if (caught.status === 409 && caught.problem?.errors?.[0]?.type === BATCH_WITHDRAWN) {
      setError(texts.batchWithdrawn);
      setWithdrawnBatch(caught.existingId);
    } else if (caught.status === 409 || caught.status === 404) {
      setOutcome({ kind: "closed" });
      setRound((current) => current + 1);
    } else if (caught.status === 422) {
      const named = caught.problem?.errors?.[0]?.type === NAMES_A_NOTIFIER;
      setError(named ? texts.namesANotifier : texts.refused);
    } else if (caught.status === 503) {
      setError(moderation.unavailable);
    } else {
      setError(decision.failed);
    }
  }

  async function answer(chosen: Answer): Promise<void> {
    if (sending !== null) return;
    setOutcome(null);
    setWithdrawnBatch(null);
    if (facts.trim() === "" || ground.trim() === "") {
      setError(decision.missingReasons);
      return;
    }
    setError(null);
    setSending(chosen);
    try {
      const decided = await answerStatementAppeal(appealId, { answer: chosen, facts, ground });
      setOutcome(
        decided.action === "restore" && state.kind === "ready"
          ? { kind: "reversed", statementId: state.file.statement.id }
          : { kind: "upheld" },
      );
      setFacts("");
      setGround("");
      setRound((current) => current + 1);
    } catch (caught) {
      refused(caught);
    } finally {
      setSending(null);
    }
  }

  if (!inBrowser) return <NoScript />;
  if (state.kind === "loading") return <p className={muted}>{texts.loading}</p>;
  if (state.kind !== "ready") return <ModerationRefused failure={state} missing={texts.notFound} />;

  const { file } = state;
  const { statement } = file;
  return (
    <div className="flex flex-col gap-8">
      <p role="status">
        <strong className="text-lg font-semibold">{STATUSES[file.status]}</strong>
      </p>
      {stale && (
        <p role="alert" className="font-medium">
          {decision.reloadFailed}
        </p>
      )}
      {outcome !== null && (
        <div aria-live="polite" className="flex flex-col gap-1 font-medium">
          {outcome.kind === "reversed" && (
            <>
              <p>{texts.reversed}</p>
              <p>
                <Link href={`/parole/${outcome.statementId}`} className={link}>
                  {texts.seeStatement}
                </Link>
              </p>
            </>
          )}
          {outcome.kind === "upheld" && <p>{texts.upheld}</p>}
          {outcome.kind === "closed" && <p>{texts.closed}</p>}
        </div>
      )}
      <section aria-labelledby={`${id}-statement`} className={`${panel} flex flex-col gap-3`}>
        <h2 id={`${id}-statement`} className="text-xl font-semibold">
          {texts.statement}
        </h2>
        <p className="font-medium">
          {file.person_name === null ? texts.noPerson : texts.of(file.person_name)}
        </p>
        <blockquote
          lang={statement.language}
          className="border-l-4 border-border pl-3 whitespace-pre-line [overflow-wrap:anywhere]"
        >
          {statement.text}
        </blockquote>
        <p className={muted}>
          {texts.visibility} {VISIBILITIES[statement.visibility]}
        </p>
      </section>
      <Section title={texts.explanation}>
        <div className={`${panel} flex flex-col gap-2`}>
          <p className={muted}>{texts.sentOn(formatDay(file.created_at))}</p>
          <p className="whitespace-pre-line [overflow-wrap:anywhere]">{file.explanation}</p>
        </div>
      </Section>
      <Decisions decisions={file.decisions} />
      {file.status === "open" && (
        <Section title={decision.decide}>
          <p>{texts.answer}</p>
          <ReasonFields
            facts={facts}
            ground={ground}
            onFacts={setFacts}
            onGround={setGround}
            hints={{ facts: texts.factsHint, ground: texts.groundHint }}
          />
          {error !== null && (
            <p role="alert" className="font-medium">
              {error}
              {withdrawnBatch !== null && (
                <>
                  {" "}
                  <Link href={`/moderation/lot/${withdrawnBatch}`} className={link}>
                    {texts.openBatch}
                  </Link>
                </>
              )}
            </p>
          )}
          <div className="flex flex-wrap gap-4">
            <button
              type="button"
              className={button}
              aria-disabled={sending !== null}
              onClick={() => void answer("reverse")}
            >
              {sending === "reverse" ? texts.reversing : texts.reverse}
            </button>
            <button
              type="button"
              className={quietButton}
              aria-disabled={sending !== null}
              onClick={() => void answer("uphold")}
            >
              {sending === "uphold" ? texts.upholding : texts.uphold}
            </button>
          </div>
        </Section>
      )}
      <p>
        <Link href="/moderation" className={link}>
          {decision.back}
        </Link>
      </p>
    </div>
  );
}
