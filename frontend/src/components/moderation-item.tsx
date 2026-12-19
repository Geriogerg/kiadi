"use client";

// A held contribution, as a moderator reads and decides it (S25): the words as sent, the checks
// of its last automatic decision, the statements it overlaps, the copy kept of its source, and
// the decisions already taken. To approve, the moderator first reads the copy again: the API
// says what an approval would publish (the page's own words, or the contributor's when the copy
// cannot show them) and what the moderator must attest. A refusal needs no reading. Both carry
// the facts and the ground. Read with the session cookie of a moderator: the page is static.
import Link from "next/link";
import { useEffect, useId, useState, type ReactNode } from "react";
import { fr } from "@/i18n/fr";
import { formatMoment } from "@/lib/contributions";
import { formatDay, formatSpoken, sourceKindLabel } from "@/lib/format";
import {
  alsoOf,
  moderationFailure,
  REASON_MAX_CHARS,
  reasonsInWords,
  type ModerationFailure,
} from "@/lib/moderation";
import {
  ApiError,
  approveContribution,
  getHeldContribution,
  previewContribution,
  rejectContribution,
  type ApprovalRefusal,
  type Attestation,
  type CheckKind,
  type CheckResult,
  type HeldContribution,
  type ModerationActionKind,
  type Preview,
  type Visibility,
} from "@/lib/paroles";
import { setSession } from "@/lib/session";
import { Rows, SourceLink } from "@/components/definition-rows";
import { NoScript, useInBrowser } from "@/components/intake";
import { ModerationRefused } from "@/components/moderation-refused";
import { button, control, link, muted, panel, quietButton } from "@/components/styles";

const { moderation } = fr;
const { item: texts } = moderation;
const KINDS: Record<CheckKind, string> = fr.contribution.checks.kinds;
const RESULTS: Record<CheckResult, string> = fr.contribution.checks.results;
const ATTESTATIONS: Record<Attestation, string> = moderation.attestations;
const REFUSALS: Record<ApprovalRefusal, string> = moderation.refusals;
const ACTIONS: Record<ModerationActionKind, string> = moderation.actions;
const VISIBILITIES: Record<Visibility, string> = moderation.visibilities;

type State = { kind: "loading" } | ModerationFailure | { kind: "ready"; item: HeldContribution };

/** What the last decision sent from this page became. */
type Outcome =
  { kind: "approved"; statementId: string | null } | { kind: "rejected" } | { kind: "conflict" };

function Section({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={`${id}-title`} className="flex flex-col gap-3">
      <h2 id={`${id}-title`} className="text-xl font-semibold">
        {title}
      </h2>
      {children}
    </section>
  );
}

function Proposal({ item }: { item: HeldContribution }) {
  const { rows } = fr.contribution.panel;
  const { entry } = item;
  const shown: [string, ReactNode][] = [];
  if (item.person !== null) {
    shown.push([
      rows.person,
      <Link key="person" href={`/personne/${item.person.id}`} className={link}>
        {item.person.name}
      </Link>,
    ]);
  }
  shown.push(
    [
      rows.text,
      <blockquote
        key="text"
        lang={entry.language}
        className="border-l-4 border-border pl-3 whitespace-pre-line"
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
  );
  if (entry.start_ms !== null && entry.end_ms !== null) {
    shown.push([
      rows.moment,
      fr.contribution.wizard.momentRange(formatMoment(entry.start_ms), formatMoment(entry.end_ms)),
    ]);
  }
  return <Rows rows={shown} />;
}

function Checks({ item }: { item: HeldContribution }) {
  const id = useId();
  if (item.checks.length === 0) return null;
  return (
    <section aria-labelledby={`${id}-title`} className="flex flex-col gap-2">
      <h2 id={`${id}-title`} className="text-xl font-semibold">
        {texts.checks}
      </h2>
      <ul aria-labelledby={`${id}-title`} className="flex list-disc flex-col gap-2 pl-6">
        {item.checks.map((check) => (
          <li key={check.kind}>
            <span className="font-medium">
              {fr.contribution.panel.check(KINDS[check.kind], RESULTS[check.result])}
            </span>
            {check.code !== null && ` ${reasonsInWords(check.code, alsoOf(check.details))}`}
          </li>
        ))}
      </ul>
    </section>
  );
}

function Overlaps({ item }: { item: HeldContribution }) {
  if (item.overlaps.length === 0) return null;
  return (
    <Section title={texts.overlaps}>
      <ul className="flex list-none flex-col gap-3">
        {item.overlaps.map((overlap) => (
          <li key={overlap.id} className={`${panel} flex flex-col gap-1`}>
            <p className="font-medium">{VISIBILITIES[overlap.visibility]}</p>
            <blockquote className="border-l-4 border-border pl-3 [overflow-wrap:anywhere]">
              {overlap.text}
            </blockquote>
            {overlap.visibility === "public" && (
              <Link href={`/parole/${overlap.id}`} className={link}>
                {texts.overlapLink}
              </Link>
            )}
          </li>
        ))}
      </ul>
    </Section>
  );
}

function Copy({ item }: { item: HeldContribution }) {
  const { evidence } = item;
  return (
    <Section title={texts.copy}>
      {evidence === null ? (
        <p>{texts.noCopy}</p>
      ) : (
        <p className="[overflow-wrap:anywhere]">
          {texts.copyRead(formatDay(evidence.captured_at))} <SourceLink url={evidence.final_url} />
        </p>
      )}
    </Section>
  );
}

function Decisions({ item }: { item: HeldContribution }) {
  if (item.decisions.length === 0) return null;
  return (
    <Section title={texts.decisions}>
      <ul className="flex list-none flex-col gap-3">
        {item.decisions.map((decision) => {
          const rows: [string, ReactNode][] = [
            [
              fr.contribution.panel.decision.facts,
              <span key="facts" className="whitespace-pre-line">
                {decision.facts}
              </span>,
            ],
            [
              fr.contribution.panel.decision.ground,
              <span key="ground" className="whitespace-pre-line">
                {decision.ground}
              </span>,
            ],
          ];
          if (decision.attestations.length > 0) {
            rows.push([
              texts.attested,
              <ul key="attested" className="list-disc pl-6">
                {decision.attestations.map((attestation) => (
                  <li key={attestation}>{ATTESTATIONS[attestation]}</li>
                ))}
              </ul>,
            ]);
          }
          return (
            <li key={decision.id} className={`${panel} flex flex-col gap-2`}>
              <p className="font-medium">
                {ACTIONS[decision.action]}
                {decision.decided_at !== null && `${fr.separator}${formatDay(decision.decided_at)}`}
              </p>
              <Rows rows={rows} />
            </li>
          );
        })}
      </ul>
    </Section>
  );
}

/** What the reading of the copy found, and what an approval would publish. */
function Reading({
  preview,
  attested,
  onAttest,
}: {
  preview: Preview;
  attested: Set<Attestation>;
  onAttest: (attestation: Attestation, checked: boolean) => void;
}) {
  const { basis } = preview;
  return (
    <div className="flex flex-col gap-4">
      {preview.findings.length > 0 && (
        <Section title={texts.findings}>
          <ul className="flex list-disc flex-col gap-2 pl-6">
            {preview.findings.map((finding) => (
              <li key={finding.kind}>
                <span className="font-medium">
                  {fr.contribution.panel.check(KINDS[finding.kind], RESULTS[finding.result])}
                </span>{" "}
                {reasonsInWords(finding.code, finding.also)}
              </li>
            ))}
          </ul>
        </Section>
      )}
      {preview.page.length > 0 && (
        <Section title={texts.page}>
          <div
            tabIndex={0}
            className={`${panel} flex max-h-80 flex-col gap-2 overflow-y-auto [overflow-wrap:anywhere]`}
          >
            {preview.page.map((paragraph, index) => (
              <p key={index}>{paragraph}</p>
            ))}
          </div>
        </Section>
      )}
      {basis.approvable && basis.text !== null ? (
        <Section title={texts.toPublish}>
          <blockquote className="border-l-4 border-border pl-3 whitespace-pre-line [overflow-wrap:anywhere]">
            {basis.text}
          </blockquote>
          <p className={muted}>{basis.from_page ? texts.fromPage : texts.fromContributor}</p>
          {basis.needs.length > 0 && (
            <fieldset className="flex flex-col gap-2">
              <legend className="font-medium">{texts.attest}</legend>
              {basis.needs.map((need) => (
                <label key={need} className="flex items-start gap-2">
                  <input
                    type="checkbox"
                    className="mt-1"
                    checked={attested.has(need)}
                    onChange={(event) => onAttest(need, event.target.checked)}
                  />
                  <span>{ATTESTATIONS[need]}</span>
                </label>
              ))}
            </fieldset>
          )}
        </Section>
      ) : (
        <div role="note" className="flex flex-col gap-1">
          <p className="font-medium">{texts.cannotApprove}</p>
          {basis.refusal !== null && <p>{REFUSALS[basis.refusal]}</p>}
        </div>
      )}
    </div>
  );
}

/** One held contribution, by its id. */
export function ModerationItem({ contributionId }: { contributionId: string }) {
  const id = useId();
  const inBrowser = useInBrowser();
  const [state, setState] = useState<State>({ kind: "loading" });
  const [round, setRound] = useState(0);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [reading, setReading] = useState(false);
  const [attested, setAttested] = useState<Set<Attestation>>(new Set());
  const [facts, setFacts] = useState("");
  const [ground, setGround] = useState("");
  const [sending, setSending] = useState<"approve" | "reject" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [stale, setStale] = useState(false);

  // Run again when the page is shown again (Next keeps it, hidden, cacheComponents), or read
  // again after a decision.
  useEffect(() => {
    const controller = new AbortController();
    getHeldContribution(contributionId, controller.signal).then(
      (found) => {
        setState({ kind: "ready", item: found });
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
          kept && current.kind === "ready" && current.item.id === contributionId ? current : next,
        );
        setStale(kept);
      },
    );
    return () => {
      controller.abort();
      // Hidden, or read again: what was read of the copy, and attested, is read again before
      // any approval; a reading asked after this point is kept.
      setPreview(null);
      setAttested(new Set());
    };
  }, [contributionId, round]);

  /** Read the contribution again, and forget what was read of its copy. */
  function reload(): void {
    setPreview(null);
    setAttested(new Set());
    setRound((current) => current + 1);
  }

  function refused(caught: unknown): void {
    if (caught instanceof ApiError && caught.status === 401) {
      setSession(null);
      setState({ kind: "signed-out" });
    } else if (caught instanceof ApiError && caught.status === 403) {
      setState({ kind: "forbidden" });
    } else if (caught instanceof ApiError && (caught.status === 409 || caught.status === 404)) {
      setOutcome({ kind: "conflict" });
      reload();
    } else if (caught instanceof ApiError && caught.status === 422) {
      setError(texts.refused);
    } else {
      setError(texts.failed);
    }
  }

  async function read(): Promise<void> {
    if (reading) return;
    setReading(true);
    setError(null);
    setOutcome(null);
    try {
      setPreview(await previewContribution(contributionId));
      setAttested(new Set());
    } catch (caught) {
      // Signed out, not a moderator, or the contribution changed: as for a decision.
      if (caught instanceof ApiError && [401, 403, 404, 409].includes(caught.status)) {
        refused(caught);
      } else {
        setError(texts.previewFailed);
      }
    } finally {
      setReading(false);
    }
  }

  function attest(attestation: Attestation, checked: boolean): void {
    setAttested((current) => {
      const next = new Set(current);
      if (checked) next.add(attestation);
      else next.delete(attestation);
      return next;
    });
  }

  async function decide(action: "approve" | "reject"): Promise<void> {
    if (sending !== null) return;
    setOutcome(null);
    if (facts.trim() === "" || ground.trim() === "") {
      setError(texts.missingReasons);
      return;
    }
    const basis = preview?.basis;
    const words = basis?.approvable ? basis.text : null;
    if (action === "approve" && (basis === undefined || words === null)) return;
    if (action === "approve" && basis?.needs.some((need) => !attested.has(need))) {
      setError(texts.missingAttestations);
      return;
    }
    setError(null);
    setSending(action);
    try {
      if (action === "approve" && basis !== undefined && words !== null) {
        const decided = await approveContribution(contributionId, {
          facts,
          ground,
          expected_text: words,
          attestations: basis.needs.filter((need) => attested.has(need)),
        });
        setOutcome({ kind: "approved", statementId: decided.statement_id });
      } else {
        await rejectContribution(contributionId, { facts, ground });
        setOutcome({ kind: "rejected" });
      }
      setFacts("");
      setGround("");
      reload();
    } catch (caught) {
      refused(caught);
    } finally {
      setSending(null);
    }
  }

  if (!inBrowser) return <NoScript />;
  if (state.kind === "loading") return <p className={muted}>{texts.loading}</p>;
  if (state.kind !== "ready") return <ModerationRefused failure={state} />;

  const { item } = state;
  const waiting = item.status === "awaiting_review";
  const approvable =
    waiting && !item.account_deleted && preview !== null && preview.basis.approvable;
  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-col gap-1">
        <p role="status">
          <strong className="text-lg font-semibold">{fr.contribution.statuses[item.status]}</strong>
        </p>
        <p className={muted}>
          {texts.proposedBy(item.contributor_handle, formatDay(item.created_at))}
        </p>
        {item.account_deleted && <p className="font-medium">{moderation.queue.accountDeleted}</p>}
      </div>
      {stale && (
        <p role="alert" className="font-medium">
          {texts.reloadFailed}
        </p>
      )}
      {outcome !== null && (
        <div role="status" className="flex flex-col gap-1 font-medium">
          {outcome.kind === "approved" && <p>{texts.approved}</p>}
          {outcome.kind === "approved" && outcome.statementId !== null && (
            <p>
              <Link href={`/parole/${outcome.statementId}`} className={link}>
                {texts.seePublished}
              </Link>
            </p>
          )}
          {outcome.kind === "rejected" && <p>{texts.rejected}</p>}
          {outcome.kind === "conflict" && <p>{texts.conflict}</p>}
        </div>
      )}
      <section className={`${panel} flex flex-col gap-3`}>
        <h2 className="text-xl font-semibold">{texts.proposal}</h2>
        <Proposal item={item} />
      </section>
      <Checks item={item} />
      <Overlaps item={item} />
      <Copy item={item} />
      <Decisions item={item} />
      {!waiting ? (
        <p className="font-medium">{texts.notWaiting}</p>
      ) : (
        <Section title={texts.decide}>
          {!item.account_deleted && (
            <div className="flex flex-col gap-2">
              <p className={muted}>{texts.previewHint}</p>
              <div>
                <button
                  type="button"
                  className={quietButton}
                  aria-disabled={reading}
                  onClick={() => void read()}
                >
                  {reading ? texts.previewing : texts.preview}
                </button>
              </div>
            </div>
          )}
          {preview !== null && !item.account_deleted && (
            <Reading preview={preview} attested={attested} onAttest={attest} />
          )}
          <div className="flex flex-col gap-1">
            <label htmlFor={`${id}-facts`} className="font-medium">
              {texts.facts}
            </label>
            <p id={`${id}-facts-hint`} className={muted}>
              {texts.factsHint}
            </p>
            <textarea
              id={`${id}-facts`}
              className={control}
              rows={4}
              maxLength={REASON_MAX_CHARS}
              aria-required
              aria-describedby={`${id}-facts-hint`}
              value={facts}
              onChange={(event) => setFacts(event.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor={`${id}-ground`} className="font-medium">
              {texts.ground}
            </label>
            <p id={`${id}-ground-hint`} className={muted}>
              {texts.groundHint}
            </p>
            <textarea
              id={`${id}-ground`}
              className={control}
              rows={2}
              maxLength={REASON_MAX_CHARS}
              aria-required
              aria-describedby={`${id}-ground-hint`}
              value={ground}
              onChange={(event) => setGround(event.target.value)}
            />
          </div>
          {error !== null && (
            <p role="alert" className="font-medium">
              {error}
            </p>
          )}
          <div className="flex flex-wrap gap-4">
            {approvable && (
              <button
                type="button"
                className={button}
                aria-disabled={sending !== null}
                onClick={() => void decide("approve")}
              >
                {sending === "approve" ? texts.approving : texts.approve}
              </button>
            )}
            <button
              type="button"
              className={quietButton}
              aria-disabled={sending !== null}
              onClick={() => void decide("reject")}
            >
              {sending === "reject" ? texts.rejecting : texts.reject}
            </button>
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
