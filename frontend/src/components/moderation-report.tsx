"use client";

// One report, as a moderator reads and decides it (S25c, ADR-0036). Nothing is read until the
// moderator asks: each reading is recorded (who read, never what), so the page never reads on
// its own. Then the notice and who sent it, the statement it names with the decisions on it,
// the other open reports about it; and, while it is open, the decision: hide the statement or
// remove it for a legal reason (both close every open report about it), or reject the report.
// Read with the session cookie of a moderator: the page is static.
import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";
import { fr } from "@/i18n/fr";
import { formatDay } from "@/lib/format";
import { moderationFailure, type ModerationFailure } from "@/lib/moderation";
import {
  actOnReport,
  ApiError,
  readReport,
  rejectReport,
  type ReportCategory,
  type ReportFile,
  type Visibility,
} from "@/lib/paroles";
import { setSession, useSession } from "@/lib/session";
import { NoScript, useInBrowser } from "@/components/intake";
import { Decisions, ReasonFields, Section } from "@/components/moderation-parts";
import { ModerationRefused } from "@/components/moderation-refused";
import { REPORT_STATUSES } from "@/components/moderation-reports";
import { button, link, muted, panel, quietButton } from "@/components/styles";

const { moderation } = fr;
const { report: texts, reports, item: decision } = moderation;
const CATEGORIES: Record<ReportCategory, string> = fr.report.categories;
const VISIBILITIES: Record<Visibility, string> = moderation.visibilities;

/** The statuses of a report still to decide. */
const OPEN = new Set<string>(["received", "acknowledged", "in_review"]);

/** The API's word for reasons that name who reported the statement. */
const NAMES_A_NOTIFIER = "names_a_notifier";

type State =
  | { kind: "unread" }
  | { kind: "loading" }
  | ModerationFailure
  | { kind: "ready"; file: ReportFile };

type Choice = "hide" | "remove_legal" | "reject";

/** What the decision sent from this page became. */
type Outcome = "hidden" | "removed" | "rejected" | "closed";

const SENDING: Record<Choice, string> = {
  hide: texts.hiding,
  remove_legal: texts.removing,
  reject: texts.rejecting,
};
const LABELS: Record<Choice, string> = {
  hide: texts.hide,
  remove_legal: texts.remove,
  reject: texts.reject,
};
const OUTCOMES: Record<Outcome, string> = {
  hidden: texts.hidden,
  removed: texts.removed,
  rejected: texts.rejected,
  closed: texts.closed,
};

function Sender({ file }: { file: ReportFile }) {
  const address = file.email_unreadable
    ? texts.unreadable
    : file.has_address
      ? texts.address
      : texts.noAddress;
  return (
    <Section title={texts.sender}>
      <div className={`${panel} flex flex-col gap-2`}>
        <p>
          {texts.category} <strong className="font-medium">{CATEGORIES[file.category]}</strong>
          {file.priority && (
            <>
              {fr.separator}
              {reports.priority}
            </>
          )}
        </p>
        <p className={muted}>{reports.receivedOn(formatDay(file.created_at))}</p>
        <p className="whitespace-pre-line [overflow-wrap:anywhere]">{file.explanation}</p>
        <p>{file.reporter_name === null ? texts.anonymous : texts.name(file.reporter_name)}</p>
        <p>{address}</p>
      </div>
    </Section>
  );
}

function Reported({ file }: { file: ReportFile }) {
  const id = useId();
  const { statement } = file;
  return (
    <section aria-labelledby={`${id}-statement`} className={`${panel} flex flex-col gap-3`}>
      <h2 id={`${id}-statement`} className="text-xl font-semibold">
        {texts.statement}
      </h2>
      {statement === null ? (
        <p>{texts.unknown}</p>
      ) : (
        <>
          <p className="font-medium">
            {file.person_name === null
              ? reports.statementNoPerson
              : reports.statement(file.person_name)}
          </p>
          <blockquote
            lang={statement.language}
            className="border-l-4 border-border pl-3 whitespace-pre-line [overflow-wrap:anywhere]"
          >
            {statement.text}
          </blockquote>
          {file.passage_text !== null && (
            <div className="flex flex-col gap-1">
              <p className="font-medium">{texts.passage}</p>
              <blockquote
                lang={statement.language}
                className="border-l-4 border-border pl-3 whitespace-pre-line [overflow-wrap:anywhere]"
              >
                {file.passage_text}
              </blockquote>
            </div>
          )}
          <p className={muted}>
            {moderation.statementAppeal.visibility} {VISIBILITIES[statement.visibility]}
          </p>
          {statement.visibility === "public" && (
            <p>
              <Link href={`/parole/${statement.id}`} className={link}>
                {texts.seeStatement}
              </Link>
            </p>
          )}
        </>
      )}
    </section>
  );
}

function Others({ file }: { file: ReportFile }) {
  if (file.other_reports.length === 0) return null;
  return (
    <Section title={texts.others}>
      <ul className="flex list-none flex-col gap-2">
        {file.other_reports.map((other) => (
          <li key={other.id}>
            <Link href={`/moderation/signalement/${other.id}`} className={link}>
              {CATEGORIES[other.category]}
            </Link>{" "}
            <span className={muted}>
              {reports.receivedOn(formatDay(other.created_at))}
              {fr.separator}
              {REPORT_STATUSES[other.status]}
            </span>
          </li>
        ))}
      </ul>
    </Section>
  );
}

export function ModerationReport({ reportId }: { reportId: string }) {
  const inBrowser = useInBrowser();
  const session = useSession();
  const [state, setState] = useState<State>({ kind: "unread" });
  const [facts, setFacts] = useState("");
  const [ground, setGround] = useState("");
  const [sending, setSending] = useState<Choice | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);

  // The request in flight, if any: a reset drops its answer, so that nothing forgotten comes back.
  const pending = useRef<AbortController | null>(null);

  // Next keeps a page it hides (cacheComponents): the notice and who sent it are forgotten
  // when it is hidden, so showing it again asks for a new, recorded, reading.
  useEffect(
    () => () => {
      pending.current?.abort();
      setState({ kind: "unread" });
      setOutcome(null);
      setError(null);
    },
    [],
  );
  // Nor do they stay on screen once the session ends or another account signs in (set while
  // rendering, as React advises for state that follows another value). "unknown" is only the
  // moment before the session is known: there is nothing to forget yet. A failure the page
  // shows stays (a refused reading has just said to sign in).
  const who = session.status === "signed-in" ? `in:${session.account.handle}` : session.status;
  const [readFor, setReadFor] = useState(who);
  const [resets, setResets] = useState(0);
  if (who !== readFor) {
    setReadFor(who);
    if (readFor !== "unknown" && (state.kind === "ready" || state.kind === "loading")) {
      setState({ kind: "unread" });
      setOutcome(null);
      setError(null);
      setResets((count) => count + 1);
    }
  }
  useEffect(() => {
    pending.current?.abort();
  }, [resets]);

  /** A new request: the one before it, if any, no longer counts. */
  function begin(): AbortSignal {
    pending.current?.abort();
    const controller = new AbortController();
    pending.current = controller;
    return controller.signal;
  }

  async function read(): Promise<void> {
    if (state.kind === "loading") return;
    const signal = begin();
    setState({ kind: "loading" });
    try {
      const file = await readReport(reportId);
      if (signal.aborted) return;
      setState({ kind: "ready", file });
    } catch (caught) {
      if (signal.aborted) return;
      const failure = moderationFailure(caught, texts.error);
      if (failure.kind === "signed-out") setSession(null);
      setState(failure);
    }
  }

  function refused(caught: unknown): void {
    if (!(caught instanceof ApiError)) {
      setError(decision.failed);
    } else if (caught.status === 401) {
      setSession(null);
      setState({ kind: "signed-out" });
    } else if (caught.status === 403) {
      setState({ kind: "forbidden" });
    } else if (caught.status === 409 || caught.status === 404) {
      setOutcome("closed");
    } else if (caught.status === 422) {
      const named = caught.problem?.errors?.[0]?.type === NAMES_A_NOTIFIER;
      setError(named ? texts.namesANotifier : texts.refused);
    } else if (caught.status === 503) {
      setError(moderation.unavailable);
    } else {
      setError(decision.failed);
    }
  }

  async function decide(chosen: Choice): Promise<void> {
    if (sending !== null || state.kind !== "ready") return;
    setOutcome(null);
    if (facts.trim() === "" || ground.trim() === "") {
      setError(decision.missingReasons);
      return;
    }
    setError(null);
    setSending(chosen);
    const signal = begin();
    try {
      const decided =
        chosen === "reject"
          ? await rejectReport(reportId, { facts, ground })
          : await actOnReport(reportId, { action: chosen, facts, ground });
      if (signal.aborted) return;
      const { file } = state;
      // A hide or a legal removal closed every open report about the statement, and is now
      // among its decisions; a rejection closes this report only.
      const onStatement = chosen !== "reject";
      setState({
        kind: "ready",
        file: {
          ...file,
          status: onStatement ? "actioned" : "rejected",
          decision_id: decided.decision_id,
          statement:
            file.statement === null || decided.visibility === null
              ? file.statement
              : { ...file.statement, visibility: decided.visibility },
          other_reports: onStatement ? [] : file.other_reports,
          decisions: onStatement
            ? [
                ...file.decisions,
                {
                  id: decided.decision_id,
                  action: decided.action,
                  facts,
                  ground,
                  attestations: [],
                  decided_at: null,
                },
              ]
            : file.decisions,
        },
      });
      setOutcome(chosen === "reject" ? "rejected" : chosen === "hide" ? "hidden" : "removed");
      setFacts("");
      setGround("");
    } catch (caught) {
      if (!signal.aborted) refused(caught);
    } finally {
      setSending(null);
    }
  }

  if (!inBrowser) return <NoScript />;
  if (state.kind === "unread" || state.kind === "loading") {
    return (
      <div className="flex flex-col gap-4">
        <p>{texts.readHint}</p>
        <div>
          <button
            type="button"
            className={button}
            aria-disabled={state.kind === "loading"}
            onClick={() => void read()}
          >
            {state.kind === "loading" ? texts.loading : texts.read}
          </button>
        </div>
      </div>
    );
  }
  if (state.kind !== "ready") return <ModerationRefused failure={state} missing={texts.notFound} />;

  const { file } = state;
  // A report decided before S25c is closed without a decision named: its status says so.
  const open = outcome !== "closed" && OPEN.has(file.status);
  const choices: Choice[] =
    file.statement === null ? ["reject"] : ["hide", "remove_legal", "reject"];
  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-col gap-1">
        <p role="status">
          <strong className="text-lg font-semibold">
            {outcome === "closed" ? OUTCOMES.closed : REPORT_STATUSES[file.status]}
          </strong>
        </p>
        <p aria-live="polite" className="font-medium">
          {outcome !== null && outcome !== "closed" && OUTCOMES[outcome]}
        </p>
      </div>
      <Sender file={file} />
      <Reported file={file} />
      <Decisions decisions={file.decisions} />
      <Others file={file} />
      {open && (
        <Section title={decision.decide}>
          <p>{texts.measures}</p>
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
            </p>
          )}
          <div className="flex flex-wrap gap-4">
            {choices.map((choice) => (
              <button
                key={choice}
                type="button"
                className={choice === "hide" ? button : quietButton}
                aria-disabled={sending !== null}
                onClick={() => void decide(choice)}
              >
                {sending === choice ? SENDING[choice] : LABELS[choice]}
              </button>
            ))}
          </div>
        </Section>
      )}
      <p>
        <Link href="/moderation/signalements" className={link}>
          {texts.back}
        </Link>
      </p>
    </div>
  );
}
