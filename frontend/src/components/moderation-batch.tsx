"use client";

// A batch of entries, as a moderator reads and decides it (S37): who sent it and under which
// licence, its sample with what the checks found on each line (the contradicted first, under an
// alert), every line of the file page by page, the importer's earlier batches, the appeal that
// waits and the decisions taken. A batch is decided as a whole: accepted or refused while it
// waits, withdrawn once accepted, restored (or its withdrawal upheld) after. Every decision
// carries the facts and the ground. Read with the session cookie of a moderator: the page is
// static.
import Link from "next/link";
import { useEffect, useId, useState, type ReactNode } from "react";
import { fr } from "@/i18n/fr";
import { formatMoment } from "@/lib/contributions";
import { formatDay, formatSpoken, sourceKindLabel } from "@/lib/format";
import {
  alsoOf,
  moderationFailure,
  reasonsInWords,
  type ModerationFailure,
} from "@/lib/moderation";
import {
  ApiError,
  decideBatch,
  getBatchEntries,
  getBatchSheet,
  type BatchDecided,
  type BatchDecision,
  type BatchEntries,
  type BatchSheet,
  type CheckKind,
  type CheckResult,
  type ContributionStatus,
  type Licence,
  type SampledLine,
  type SampleVerdict,
} from "@/lib/paroles";
import { setSession } from "@/lib/session";
import { Rows, SourceLink } from "@/components/definition-rows";
import { NoScript, useInBrowser } from "@/components/intake";
import { ContributorAppeal, Decisions, ReasonFields, Section } from "@/components/moderation-parts";
import { ModerationRefused } from "@/components/moderation-refused";
import { button, link, muted, panel, quietButton } from "@/components/styles";

const { moderation } = fr;
const { batch: texts, item } = moderation;
const KINDS: Record<CheckKind, string> = fr.contribution.checks.kinds;
const RESULTS: Record<CheckResult, string> = fr.contribution.checks.results;
const VERDICTS: Record<SampleVerdict, string> = texts.verdicts;
const LICENCES: Record<Licence, string> = fr.contribution.batch.licences;
const STATUSES: Record<ContributionStatus, string> = fr.contribution.batch.statuses;

// S25c: reasons that name who reported a statement are refused, in this fixed word.
const NAMES_A_NOTIFIER = "names_a_notifier";

type State = { kind: "loading" } | ModerationFailure | { kind: "ready"; sheet: BatchSheet };

/** What the last decision sent from this page became. */
type Outcome =
  { kind: "decided"; decision: BatchDecision; decided: BatchDecided } | { kind: "conflict" };

function said(decision: BatchDecision, decided: BatchDecided): string {
  switch (decision) {
    case "approval":
      return texts.accepted(decided.statements, decided.left_out);
    case "refusal":
      return texts.refused;
    case "withdrawal":
      return texts.withdrawn(decided.statements);
    case "restoration":
      return texts.restored(decided.statements);
    case "upholding":
      return texts.upheld;
  }
}

/**
 * Who the line gives the words to: the person the site presents under its Wikidata item, or
 * that the site does not present them (such a line is never published).
 */
function LinePerson({ person }: { person: SampledLine["person"] }) {
  if (person.id === null || person.name === null) {
    return <>{texts.personGone(person.wikidata_qid)}</>;
  }
  return (
    <>
      <Link href={`/personne/${person.id}`} className={link}>
        {person.name}
      </Link>{" "}
      {texts.personItem(person.wikidata_qid)}
    </>
  );
}

/** A line of the file: the person, the words, their source, and when they were said. */
function Entry({ line }: { line: Pick<SampledLine, "entry" | "person"> }) {
  const { rows } = fr.contribution.panel;
  const { entry } = line;
  const shown: [string, ReactNode][] = [
    [rows.person, <LinePerson key="person" person={line.person} />],
    [
      rows.text,
      <blockquote
        key="text"
        lang={entry.language}
        className="border-l-4 border-border pl-3 whitespace-pre-line [overflow-wrap:anywhere]"
      >
        {entry.text}
      </blockquote>,
    ],
    [rows.source, <SourceLink key="source" url={entry.source_url} />],
    [rows.kind, sourceKindLabel({ kind: entry.source_kind, url: entry.source_url })],
    [
      rows.date,
      entry.spoken_at === null ? fr.contribution.panel.noDate : formatSpoken(entry.spoken_at),
    ],
  ];
  if (entry.start_ms !== null && entry.end_ms !== null) {
    shown.push([
      rows.moment,
      fr.contribution.wizard.momentRange(formatMoment(entry.start_ms), formatMoment(entry.end_ms)),
    ]);
  }
  return <Rows rows={shown} />;
}

function Sampled({ line }: { line: SampledLine }) {
  const id = useId();
  return (
    <li aria-labelledby={`${id}-line`} className={`${panel} flex flex-col gap-2`}>
      <h3 id={`${id}-line`} className="font-semibold">
        {texts.line(line.line)}
      </h3>
      <p className="font-medium">{VERDICTS[line.verdict]}</p>
      <Entry line={line} />
      {line.checks.length > 0 && (
        <ul className="flex list-disc flex-col gap-1 pl-6">
          {line.checks.map((check) => (
            <li key={check.kind}>
              <span className="font-medium">
                {fr.contribution.panel.check(KINDS[check.kind], RESULTS[check.result])}
              </span>
              {check.code !== null && ` ${reasonsInWords(check.code, alsoOf(check.details))}`}
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

function Sample({ sheet }: { sheet: BatchSheet }) {
  const id = useId();
  if (sheet.sample.length === 0) return null;
  return (
    <section aria-labelledby={`${id}-title`} className="flex flex-col gap-3">
      <h2 id={`${id}-title`} className="text-xl font-semibold">
        {texts.sample}
      </h2>
      <p className={muted}>{texts.sampleIntro}</p>
      <ul aria-labelledby={`${id}-title`} className="flex list-none flex-col gap-3">
        {sheet.sample.map((line) => (
          <Sampled key={line.line} line={line} />
        ))}
      </ul>
    </section>
  );
}

type LinesState =
  { kind: "loading" } | { kind: "failed" } | { kind: "ready"; lines: BatchEntries["lines"] };

/** Every line of the file, in its order, a page at a time. */
function Lines({ batchId }: { batchId: string }) {
  const id = useId();
  const [state, setState] = useState<LinesState>({ kind: "loading" });
  const [next, setNext] = useState<number | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreFailed, setMoreFailed] = useState(false);

  useEffect(() => {
    let current = true;
    getBatchEntries(batchId).then(
      (page) => {
        if (!current) return;
        setState({ kind: "ready", lines: page.lines });
        setNext(page.next_after);
      },
      () => {
        if (current) setState({ kind: "failed" });
      },
    );
    return () => {
      current = false;
    };
  }, [batchId]);

  async function more(): Promise<void> {
    if (loadingMore || next === null) return;
    setLoadingMore(true);
    setMoreFailed(false);
    try {
      const page = await getBatchEntries(batchId, next);
      setState((current) =>
        current.kind === "ready"
          ? { kind: "ready", lines: [...current.lines, ...page.lines] }
          : current,
      );
      setNext(page.next_after);
    } catch {
      setMoreFailed(true);
    } finally {
      setLoadingMore(false);
    }
  }

  return (
    <section aria-labelledby={`${id}-title`} className="flex flex-col gap-3">
      <h2 id={`${id}-title`} className="text-xl font-semibold">
        {texts.entries}
      </h2>
      <p className={muted}>{texts.entriesIntro}</p>
      {state.kind === "loading" && <p className={muted}>{item.loading}</p>}
      {state.kind === "failed" && <p className="font-medium">{texts.moreError}</p>}
      {state.kind === "ready" && (
        <ol aria-labelledby={`${id}-title`} className="flex list-none flex-col gap-3">
          {state.lines.map((each) => (
            <li key={each.line} className={`${panel} flex flex-col gap-2`}>
              <p className="font-semibold">{texts.line(each.line)}</p>
              <Entry line={each} />
            </li>
          ))}
        </ol>
      )}
      {moreFailed && <p className="font-medium">{texts.moreError}</p>}
      {state.kind === "ready" && next !== null && (
        <div>
          <button
            type="button"
            className={quietButton}
            aria-disabled={loadingMore}
            onClick={() => void more()}
          >
            {loadingMore ? texts.loadingMore : texts.more}
          </button>
        </div>
      )}
    </section>
  );
}

function Earlier({ sheet }: { sheet: BatchSheet }) {
  if (sheet.earlier.length === 0) return null;
  return (
    <Section title={texts.earlier}>
      <ul className="flex list-disc flex-col gap-1 pl-6">
        {sheet.earlier.map((each) => (
          <li key={each.id}>
            <Link href={`/moderation/lot/${each.id}`} className={link}>
              {texts.earlierItem(formatDay(each.created_at), STATUSES[each.status])}
            </Link>
            {each.contradicted > 0 &&
              `${fr.separator}${texts.earlierContradicted(each.contradicted)}`}
          </li>
        ))}
      </ul>
    </Section>
  );
}

/** The decisions a batch is open to now, by its status. */
function open(sheet: BatchSheet): BatchDecision[] {
  switch (sheet.status) {
    case "awaiting_review":
      return sheet.account_deleted ? ["refusal"] : ["approval", "refusal"];
    case "published":
      return ["withdrawal"];
    case "hidden_moderated":
      return sheet.appeal === null ? ["restoration"] : ["restoration", "upholding"];
    default:
      return [];
  }
}

const LABELS: Record<BatchDecision, { idle: string; sending: string }> = {
  approval: { idle: texts.accept, sending: texts.accepting },
  refusal: { idle: texts.refuse, sending: texts.refusing },
  withdrawal: { idle: texts.withdraw, sending: texts.withdrawing },
  restoration: { idle: texts.restore, sending: texts.restoring },
  upholding: { idle: texts.uphold, sending: texts.upholding },
};

export function ModerationBatch({ batchId }: { batchId: string }) {
  const inBrowser = useInBrowser();
  const [state, setState] = useState<State>({ kind: "loading" });
  const [round, setRound] = useState(0);
  const [facts, setFacts] = useState("");
  const [ground, setGround] = useState("");
  const [sending, setSending] = useState<BatchDecision | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [stale, setStale] = useState(false);

  // Run again when the page is shown again (Next keeps it, hidden, cacheComponents), or read
  // again after a decision.
  useEffect(() => {
    const controller = new AbortController();
    getBatchSheet(batchId, controller.signal).then(
      (found) => {
        setState({ kind: "ready", sheet: found });
        setStale(false);
      },
      (caught: unknown) => {
        if (controller.signal.aborted) return;
        const next = moderationFailure(caught, texts.error);
        if (next.kind === "signed-out") setSession(null);
        // Read again after a decision: what is shown stays, said to be maybe out of date,
        // unless the account can no longer read it.
        const kept = next.kind === "failed" || next.kind === "missing";
        setState((current) =>
          kept && current.kind === "ready" && current.sheet.id === batchId ? current : next,
        );
        setStale(kept);
      },
    );
    return () => {
      controller.abort();
    };
  }, [batchId, round]);

  function refused(caught: unknown): void {
    if (caught instanceof ApiError && caught.status === 401) {
      setSession(null);
      setState({ kind: "signed-out" });
    } else if (caught instanceof ApiError && caught.status === 403) {
      setState({ kind: "forbidden" });
    } else if (caught instanceof ApiError && (caught.status === 409 || caught.status === 404)) {
      setOutcome({ kind: "conflict" });
      setRound((current) => current + 1);
    } else if (caught instanceof ApiError && caught.status === 422) {
      const named = caught.problem?.errors?.[0]?.type === NAMES_A_NOTIFIER;
      setError(named ? texts.namesANotifier : texts.invalid);
    } else {
      setError(item.failed);
    }
  }

  async function decide(decision: BatchDecision): Promise<void> {
    if (sending !== null) return;
    setOutcome(null);
    if (facts.trim() === "" || ground.trim() === "") {
      setError(item.missingReasons);
      return;
    }
    setError(null);
    setSending(decision);
    try {
      const decided = await decideBatch(batchId, decision, { facts, ground });
      setOutcome({ kind: "decided", decision, decided });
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

  const { sheet } = state;
  const { rows } = fr.contribution.batch;
  const decisions = open(sheet);
  const sampling = sheet.status === "submitted" || sheet.status === "auto_checking";
  const shown: [string, ReactNode][] = [
    [rows.licence, LICENCES[sheet.licence]],
    [rows.entries, sheet.entries],
    [rows.skipped, sheet.skipped],
  ];
  if (sheet.statements > 0)
    shown.push([rows.published, fr.contributor.published(sheet.statements)]);
  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-col gap-1">
        <p role="status">
          <strong className="text-lg font-semibold">{STATUSES[sheet.status]}</strong>
        </p>
        <p className={muted}>{texts.sentBy(sheet.importer_handle, formatDay(sheet.created_at))}</p>
        {sheet.account_deleted && <p className="font-medium">{moderation.queue.accountDeleted}</p>}
      </div>
      {stale && (
        <p role="alert" className="font-medium">
          {texts.reloadFailed}
        </p>
      )}
      {outcome !== null && (
        <p role="status" className="font-medium">
          {outcome.kind === "decided" ? said(outcome.decision, outcome.decided) : texts.conflict}
        </p>
      )}
      {sheet.contradicted && (
        <p role="alert" className="font-medium">
          {texts.contradictedAlert}
        </p>
      )}
      <section className={`${panel} flex flex-col gap-3`}>
        <Rows rows={shown} />
      </section>
      <Sample sheet={sheet} />
      <Lines batchId={batchId} />
      <Earlier sheet={sheet} />
      {sheet.appeal !== null && (
        <ContributorAppeal
          appeal={sheet.appeal}
          decisions={sheet.decisions}
          {...(sheet.status === "hidden_moderated" ? { answer: texts.appealAnswer } : {})}
        />
      )}
      <Decisions decisions={sheet.decisions} />
      {sampling && <p className="font-medium">{texts.sampling}</p>}
      {!sampling && decisions.length === 0 && <p className="font-medium">{texts.notWaiting}</p>}
      {decisions.length > 0 && (
        <Section title={texts.decide}>
          {decisions.includes("approval") && <p className={muted}>{texts.acceptHint}</p>}
          {decisions.includes("withdrawal") && <p className={muted}>{texts.withdrawHint}</p>}
          <ReasonFields
            facts={facts}
            ground={ground}
            onFacts={setFacts}
            onGround={setGround}
            {...(decisions.includes("withdrawal") || decisions.includes("restoration")
              ? { hints: { facts: texts.notifierFactsHint, ground: texts.notifierGroundHint } }
              : {})}
          />
          {error !== null && (
            <p role="alert" className="font-medium">
              {error}
            </p>
          )}
          <div className="flex flex-wrap gap-4">
            {decisions.map((decision, index) => (
              <button
                key={decision}
                type="button"
                className={index === 0 ? button : quietButton}
                aria-disabled={sending !== null}
                onClick={() => void decide(decision)}
              >
                {sending === decision ? LABELS[decision].sending : LABELS[decision].idle}
              </button>
            ))}
          </div>
        </Section>
      )}
      <p>
        <Link href="/moderation" className={link}>
          {texts.back}
        </Link>
      </p>
    </div>
  );
}
