"use client";

// One contribution of the account (roadmap S24): what was proposed, where it is in its life,
// and what the checks of its last decision found, in words. While the checks run, the browser
// asks the API again every 2 s; it stops at the decision. Read with the session cookie: the
// page itself is static.
import Link from "next/link";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { fr } from "@/i18n/fr";
import { formatMoment } from "@/lib/contributions";
import { formatDay, formatSpoken, sourceKindLabel } from "@/lib/format";
import {
  ApiError,
  getContribution,
  withdrawContribution,
  type BatchContribution,
  type CheckKind,
  type CheckResult,
  type Contribution,
  type ContributionCheck,
  type ContributionStatus,
  type ContributorDecision,
  type Licence,
  type PersonContribution,
  type PublicCheckCode,
  type StatementContribution,
} from "@/lib/paroles";
import { setSession } from "@/lib/session";
import { AppealForm, YourAppeal, type AppealOutcome } from "@/components/contribution-appeal";
import { Rows, SourceLink } from "@/components/definition-rows";
import { NoScript, useInBrowser } from "@/components/intake";
import { link, muted, panel, quietButton } from "@/components/styles";

/** How often a contribution whose checks run is read again. */
export const POLL_MS = 2000;

const { contribution: texts } = fr;
const STATUSES: Record<ContributionStatus, string> = texts.statuses;
const HELP: Record<ContributionStatus, string> = texts.statusHelp;
const KINDS: Record<CheckKind, string> = texts.checks.kinds;
const RESULTS: Record<CheckResult, string> = texts.checks.results;
const CODES: Record<PublicCheckCode, string> = texts.checks.codes;
const BATCH_STATUSES: Record<ContributionStatus, string> = texts.batch.statuses;
const BATCH_HELP: Record<ContributionStatus, string> = texts.batch.statusHelp;
const LICENCES: Record<Licence, string> = texts.batch.licences;

type State =
  | { kind: "loading" }
  | { kind: "signed-out" }
  | { kind: "missing" }
  | { kind: "failed"; message: string }
  | { kind: "ready"; contribution: Contribution };

/**
 * Whether the checks of a contribution may still change it: the worker has it, or will. A batch's
 * are those of its sample (S37).
 */
function running(contribution: Contribution): boolean {
  return (
    contribution.kind !== "add_person" &&
    (contribution.status === "submitted" || contribution.status === "auto_checking")
  );
}

function failure(error: unknown): State {
  if (!(error instanceof ApiError)) return { kind: "failed", message: texts.panel.error };
  if (error.status === 401) return { kind: "signed-out" };
  if (error.status === 404 || error.status === 422) return { kind: "missing" };
  if (error.status === 503) return { kind: "failed", message: texts.panel.unavailable };
  return { kind: "failed", message: texts.panel.error };
}

/**
 * What a moderator did since to the statement the contribution published, if it is no longer
 * public (S25c): the label the page shows in place of "published".
 */
function moderated(contribution: Contribution): string | null {
  if (contribution.status !== "published" || contribution.decision === null) return null;
  const { action } = contribution.decision;
  if (action === "hide" || action === "uphold") return texts.moderated.hidden;
  if (action === "remove_legal") return texts.moderated.removed;
  return null;
}

/** Whether an appeal reopened the contribution: a moderator reads it again (S25c). */
function appealed(contribution: Contribution): boolean {
  return contribution.appeal?.status === "open";
}

function personWaiting(contribution: Contribution): boolean {
  return contribution.kind === "add_person" && contribution.status === "submitted";
}

/** What the status means for this contribution: a person is added, not published. */
function statusHelp(contribution: Contribution): string {
  if (appealed(contribution)) return texts.appeal.waitingHelp;
  if (moderated(contribution) !== null) return texts.moderated.help;
  if (contribution.kind === "import_batch") return BATCH_HELP[contribution.status];
  if (contribution.kind === "add_person") {
    if (contribution.status === "submitted") return texts.person.waitingHelp;
    if (contribution.status === "published") return texts.person.publishedHelp;
    if (contribution.status === "rejected") return texts.person.rejectedHelp;
  }
  return HELP[contribution.status];
}

/** Where the contribution is in its life, in a short label: the page and the list show it. */
export function statusLabel(contribution: Contribution): string {
  if (appealed(contribution)) return texts.appeal.waiting;
  if (personWaiting(contribution)) return texts.person.waiting;
  if (contribution.kind === "import_batch") return BATCH_STATUSES[contribution.status];
  return moderated(contribution) ?? STATUSES[contribution.status];
}

/** Where the contribution is in its life, in a short label and a sentence. */
function Status({ contribution }: { contribution: Contribution }) {
  const reopened = appealed(contribution);
  const label = statusLabel(contribution);
  const help = statusHelp(contribution);
  return (
    <div className="flex flex-col gap-1">
      {/* Read when it changes: the checks decide while the page is open. */}
      <p role="status">
        <strong className="text-lg font-semibold">{label}</strong>
        {fr.separator}
        <span>{help}</span>
      </p>
      <p className={muted}>
        {texts.panel.proposedOn(formatDay(contribution.created_at))}
        {/* While an appeal reopened it, nothing is decided: its former day would mislead. */}
        {contribution.decided_at !== null &&
          !reopened &&
          ` ${texts.panel.decidedOn(formatDay(contribution.decided_at))}`}
      </p>
    </div>
  );
}

function ProposedStatement({ proposal }: { proposal: StatementContribution }) {
  const { rows } = texts.panel;
  const shown: [string, ReactNode][] = [];
  if (proposal.person !== null) {
    shown.push([
      rows.person,
      <Link key="person" href={`/personne/${proposal.person.id}`} className={link}>
        {proposal.person.name}
      </Link>,
    ]);
  }
  shown.push(
    [
      rows.text,
      <blockquote
        key="text"
        lang={proposal.language}
        className="border-l-4 border-border pl-3 whitespace-pre-line"
      >
        {proposal.text}
      </blockquote>,
    ],
    [rows.source, <SourceLink key="source" url={proposal.source.url} />],
    [rows.kind, sourceKindLabel(proposal.source)],
    [
      rows.date,
      proposal.spoken_at === null ? texts.panel.noDate : formatSpoken(proposal.spoken_at),
    ],
  );
  if (proposal.timestamp !== null) {
    shown.push([
      rows.moment,
      texts.wizard.momentRange(
        formatMoment(proposal.timestamp.start_ms),
        formatMoment(proposal.timestamp.end_ms),
      ),
    ]);
  }
  return <Rows rows={shown} />;
}

function ProposedPerson({ proposal }: { proposal: PersonContribution }) {
  const person = proposal.proposed_person;
  const { rows } = texts.person;
  const shown: [string, ReactNode][] = [
    [rows.name, person.name],
    [rows.role, person.public_role],
    [rows.page, <SourceLink key="page" url={person.source_url} />],
  ];
  if (person.wikidata_qid !== null) shown.push([rows.qid, person.wikidata_qid]);
  return <Rows rows={shown} />;
}

/** A batch of entries (S37): its licence, its lines, and once accepted what it published. */
/** The statuses of a batch that waits for its sample or a moderator's decision. */
const BATCH_WAITS = new Set<ContributionStatus>([
  "submitted",
  "auto_checking",
  "awaiting_review",
  "under_dispute",
]);
/** Above this many lines left out, the page counts them and folds their numbers. */
const SKIPPED_LISTED = 20;

function Skipped({ lines }: { lines: number[] }) {
  const words = texts.batch;
  if (lines.length <= SKIPPED_LISTED) return <>{words.skipped(lines)}</>;
  return (
    <>
      <p>{words.skippedCount(lines.length)}</p>
      <details>
        <summary>{words.skippedNumbers}</summary>
        <p className="[overflow-wrap:anywhere]">{lines.join(", ")}</p>
      </details>
    </>
  );
}

function ProposedBatch({ batch }: { batch: BatchContribution }) {
  const words = texts.batch;
  const shown: [string, ReactNode][] = [
    [words.rows.licence, LICENCES[batch.licence]],
    [
      words.rows.entries,
      BATCH_WAITS.has(batch.status)
        ? words.entriesWaiting(batch.entries)
        : words.entries(batch.entries),
    ],
  ];
  if (batch.skipped.length > 0) {
    shown.push([words.rows.skipped, <Skipped key="skipped" lines={batch.skipped} />]);
  }
  if (batch.published !== null) {
    shown.push([
      words.rows.published,
      words.published(batch.published, batch.entries - batch.published),
    ]);
  }
  return <Rows rows={shown} />;
}

/** What the contribution proposes: words, a person, or a batch of entries. */
function Proposal({ contribution }: { contribution: Contribution }) {
  if (contribution.kind === "add_statement") return <ProposedStatement proposal={contribution} />;
  if (contribution.kind === "add_person") return <ProposedPerson proposal={contribution} />;
  return <ProposedBatch batch={contribution} />;
}

function Checks({ checks }: { checks: ContributionCheck[] }) {
  const id = useId();
  if (checks.length === 0) return null;
  return (
    <section aria-labelledby={`${id}-title`} className="flex flex-col gap-2">
      <h2 id={`${id}-title`} className="text-xl font-semibold">
        {texts.panel.checks}
      </h2>
      <ul aria-labelledby={`${id}-title`} className="flex list-disc flex-col gap-2 pl-6">
        {checks.map((check) => (
          <li key={check.kind}>
            <span className="font-medium">
              {texts.panel.check(KINDS[check.kind], RESULTS[check.result])}
            </span>
            {check.code !== null && ` ${CODES[check.code]}`}
          </li>
        ))}
      </ul>
    </section>
  );
}

/**
 * What the contributor may do against a decision: nothing for one in their favour; the outside
 * means for one that answers their appeal; the form below while it may be appealed, or the appeal
 * while it is examined; the contact point for a legal removal, which the site does not take an
 * appeal on; the outside means only once its days to appeal have passed.
 */
function Redress({ decision, contested }: { decision: ContributorDecision; contested: boolean }) {
  const words = texts.panel.decision;
  if (decision.action === "approve" || decision.action === "restore") return null;
  if (decision.final) {
    return (
      <p className={muted}>
        {texts.appeal.final}{" "}
        <Link href="/contact-dsa#contester" className={link}>
          {texts.appeal.contactLink}
        </Link>
      </p>
    );
  }
  if (decision.appealable_until !== null || contested) return null;
  if (decision.action !== "remove_legal") return <p className={muted}>{words.late}</p>;
  return (
    <p className={muted}>
      {words.contest}{" "}
      <Link href="/contact-dsa#contester" className={link}>
        {words.contestLink}
      </Link>
    </p>
  );
}

/** A moderator's decision on the contribution: what it did, its reasons, who took it and when. */
function Decision({
  decision,
  contested,
  actions = texts.panel.decision.actions,
}: {
  decision: ContributorDecision;
  contested: boolean;
  /** How each decision is said: of a proposal, or of a batch (S37). */
  actions?: Record<ContributorDecision["action"], string>;
}) {
  const id = useId();
  const words = texts.panel.decision;
  const rows: [string, ReactNode][] = [];
  if (decision.facts !== null) {
    rows.push([
      words.facts,
      <span key="facts" className="whitespace-pre-line">
        {decision.facts}
      </span>,
    ]);
  }
  rows.push([
    words.ground,
    <span key="ground" className="whitespace-pre-line">
      {decision.ground}
    </span>,
  ]);
  return (
    <section aria-labelledby={`${id}-title`} className={`${panel} flex flex-col gap-3`}>
      <h2 id={`${id}-title`} className="text-xl font-semibold">
        {words.title}
      </h2>
      <p className="font-medium">{actions[decision.action]}</p>
      <Rows rows={rows} />
      <p className={muted}>
        {decision.automated ? words.automated : words.byPerson}{" "}
        {words.on(formatDay(decision.decided_at))}
      </p>
      <Redress decision={decision} contested={contested} />
    </section>
  );
}

/** An automatic refusal (art. 17 DSA): how it was taken, on what ground, and what may be done. */
function AutomaticRefusal() {
  return (
    <p className={muted}>
      {texts.appeal.automatic}{" "}
      <Link href="/contact-dsa" className={link}>
        {texts.appeal.contactLink}
      </Link>
    </p>
  );
}

/**
 * Whether its contributor may still withdraw the contribution: nothing decided it yet. One that
 * an appeal reopened is not theirs to withdraw: the appeal is answered (S25c).
 */
function withdrawable(contribution: Contribution): boolean {
  return (
    (contribution.status === "submitted" || contribution.status === "awaiting_review") &&
    !appealed(contribution)
  );
}

/** The decision the contributor may appeal now, when the API gave it a last day. */
function appealable(
  decision: ContributorDecision | null,
): (ContributorDecision & { appealable_until: string }) | null {
  return decision !== null && decision.appealable_until !== null
    ? { ...decision, appealable_until: decision.appealable_until }
    : null;
}

/** One contribution of the signed-in account, by its id. */
export function ContributionPanel({
  contributionId,
  pollMs = POLL_MS,
}: {
  contributionId: string;
  pollMs?: number;
}) {
  const inBrowser = useInBrowser();
  const [state, setState] = useState<State>({ kind: "loading" });
  const [round, setRound] = useState(0);
  const [withdrawing, setWithdrawing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Counts every read and every change: an answer is kept only if nothing happened since it was
  // asked (a withdrawal made meanwhile is newer than it).
  const latest = useRef(0);
  const shown = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function load(): Promise<void> {
      const asked = ++latest.current;
      try {
        const found = await getContribution(contributionId, controller.signal);
        if (asked !== latest.current) return;
        shown.current = true;
        setState({ kind: "ready", contribution: found });
        if (running(found)) timer = setTimeout(() => void load(), pollMs);
      } catch (caught) {
        if (controller.signal.aborted || asked !== latest.current) return;
        const next = failure(caught);
        if (next.kind === "signed-out") setSession(null);
        // A read that fails while the contribution is shown is tried again: it stays shown.
        if (shown.current && next.kind === "failed") {
          timer = setTimeout(() => void load(), pollMs);
        } else {
          setState(next);
        }
      }
    }
    void load();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [contributionId, pollMs, round]);

  async function withdraw(): Promise<void> {
    if (withdrawing) return;
    setWithdrawing(true);
    setError(null);
    try {
      const withdrawn = await withdrawContribution(contributionId);
      latest.current += 1;
      setState({ kind: "ready", contribution: withdrawn });
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 409) {
        setError(texts.panel.tooLate);
        setRound((current) => current + 1); // the checks took it: read where it is now
      } else if (caught instanceof ApiError && caught.status === 401) {
        setSession(null);
        setState({ kind: "signed-out" });
      } else {
        setError(texts.panel.withdrawFailed);
      }
    } finally {
      setWithdrawing(false);
    }
  }

  function appealOutcome(outcome: AppealOutcome): void {
    setError(null);
    if (outcome.kind === "sent") {
      latest.current += 1;
      setState({ kind: "ready", contribution: outcome.contribution });
    } else if (outcome.kind === "refused") {
      setError(texts.appeal.refusals[outcome.word]);
      setRound((current) => current + 1); // the decision changed, or its days passed: read again
    } else {
      setSession(null);
      setState({ kind: "signed-out" });
    }
  }

  if (!inBrowser) return <NoScript />;
  if (state.kind === "loading") return <p className={muted}>{texts.panel.loading}</p>;
  if (state.kind === "signed-out") {
    return (
      <div className="flex flex-col gap-4">
        <p>{texts.panel.signedOut}</p>
        <p>
          <Link href="/connexion" className={link}>
            {fr.account.nav.signIn}
          </Link>
        </p>
      </div>
    );
  }
  if (state.kind === "missing") return <p role="alert">{texts.panel.notFound}</p>;
  if (state.kind === "failed") return <p role="alert">{state.message}</p>;

  const { contribution } = state;
  const open = appealable(contribution.decision);
  const contested =
    contribution.decision !== null &&
    contribution.appeal !== null &&
    contribution.appeal.status === "open" &&
    contribution.appeal.decision_id === contribution.decision.id;
  return (
    <div className="flex flex-col gap-8">
      <Status contribution={contribution} />
      {contribution.kind === "add_statement" &&
        contribution.status === "published" &&
        contribution.statement_id !== null && (
          <p>
            <Link href={`/parole/${contribution.statement_id}`} className={link}>
              {texts.panel.published}
            </Link>
          </p>
        )}
      {contribution.kind === "add_person" && contribution.person !== null && (
        <p>
          <Link href={`/personne/${contribution.person.id}`} className={link}>
            {texts.person.seePerson}
          </Link>
        </p>
      )}
      {contribution.kind === "add_statement" && contribution.batch_id !== null && (
        <p>
          <Link href={`/compte/contributions/${contribution.batch_id}`} className={link}>
            {texts.batch.ofBatch}
          </Link>
        </p>
      )}
      <section className={`${panel} flex flex-col gap-3`}>
        <h2 className="text-xl font-semibold">{texts.panel.proposal}</h2>
        <Proposal contribution={contribution} />
      </section>
      {contribution.decision !== null && (
        <Decision
          decision={contribution.decision}
          contested={contested}
          {...(contribution.kind === "import_batch" ? { actions: texts.batch.decisions } : {})}
        />
      )}
      {open !== null && (
        <AppealForm
          key={open.id}
          contributionId={contributionId}
          decision={open}
          onOutcome={appealOutcome}
        />
      )}
      {contribution.appeal !== null && <YourAppeal appeal={contribution.appeal} />}
      {contribution.kind === "add_statement" && <Checks checks={contribution.checks} />}
      {contribution.status === "auto_rejected" && <AutomaticRefusal />}
      {error !== null && (
        <p role="alert" className="font-medium">
          {error}
        </p>
      )}
      {withdrawable(contribution) && (
        <div className="flex flex-col gap-2">
          <p className={muted}>{texts.panel.withdrawHint}</p>
          <div>
            <button
              type="button"
              className={quietButton}
              aria-disabled={withdrawing}
              onClick={() => void withdraw()}
            >
              {withdrawing ? texts.panel.withdrawing : texts.panel.withdraw}
            </button>
          </div>
        </div>
      )}
      <p className="flex flex-wrap gap-4">
        <Link href="/compte/contributions" className={link}>
          {texts.panel.all}
        </Link>
        <Link href="/contribuer" className={link}>
          {texts.panel.another}
        </Link>
      </p>
    </div>
  );
}
