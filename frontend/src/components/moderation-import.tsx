"use client";

// An entry an import held, as a moderator reads and decides it (S35b): why it was held, what it
// changes of the site, before and after, and the statement as the entry says. An approval sends
// back what was read (`seen`) and what the moderator attests; nothing is attested when only the
// source changes. Nobody is told: the entry came from a bot. Read with the session cookie of a
// moderator: the page is static.
import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import { fr } from "@/i18n/fr";
import { formatDay, formatSpoken } from "@/lib/format";
import { moderationFailure, type ModerationFailure } from "@/lib/moderation";
import {
  ApiError,
  approveImport,
  getImportSheet,
  rejectImport,
  type Attestation,
  type Compared,
  type ImportSheet,
  type ImportSide,
} from "@/lib/paroles";
import { setSession } from "@/lib/session";
import { Rows, SourceLink } from "@/components/definition-rows";
import { NoScript, useInBrowser } from "@/components/intake";
import { Decisions, ReasonFields, Section } from "@/components/moderation-parts";
import { ModerationRefused } from "@/components/moderation-refused";
import { button, link, muted, panel, quietButton } from "@/components/styles";

const { moderation } = fr;
const { import: texts, imports, item: shared } = moderation;
const ATTESTATIONS: Record<Attestation, string> = moderation.attestations;
const COMPARED: Record<Compared, string> = texts.compared;
const LICENCES: Record<string, string> = fr.contribution.batch.licences;

type State = { kind: "loading" } | ModerationFailure | { kind: "ready"; sheet: ImportSheet };

/** What the last decision sent from this page became. */
type Outcome =
  | { kind: "published"; statementId: string }
  | { kind: "still-hidden" | "source-updated" | "refused-new" | "refused-change" | "conflict" };

const OUTCOMES: Record<Outcome["kind"], string> = {
  published: texts.published,
  "still-hidden": texts.stillHidden,
  "source-updated": texts.sourceUpdated,
  "refused-new": texts.refusedNew,
  "refused-change": texts.refusedChange,
  conflict: texts.conflict,
};

function Words({ side }: { side: ImportSide }) {
  return (
    <blockquote
      lang={side.language}
      className="border-l-4 border-border pl-3 whitespace-pre-line [overflow-wrap:anywhere]"
    >
      {side.text}
    </blockquote>
  );
}

/** One side of a change; null when its value is a position nobody reads. */
function value(side: ImportSide, compared: Compared): ReactNode {
  switch (compared) {
    case "person":
      return side.person.name;
    case "text":
      return <Words side={side} />;
    case "language":
      return side.language;
    case "spoken_at":
      return formatSpoken(side.spoken_at);
    case "source_title":
      return side.source_title ?? texts.none;
    case "source_url":
      return <SourceLink url={side.source_url} />;
    case "source_published_at":
      return side.source_published_at === null
        ? texts.none
        : formatSpoken(side.source_published_at);
    case "source_publisher":
      return side.source_publisher ?? texts.none;
    case "source_licence":
      return side.source_licence === null
        ? texts.none
        : (LICENCES[side.source_licence] ?? side.source_licence);
    case "moment":
    case "record":
    case "source_record":
      return null;
  }
}

function Changes({ sheet }: { sheet: ImportSheet }) {
  const isNew = sheet.kind === "new_statement";
  if (sheet.changed.length === 0) return isNew ? null : <p>{texts.unchanged}</p>;
  const title = isNew ? texts.sourceChanges : texts.changes;
  return (
    <Section title={title}>
      <ul aria-label={title} className="flex list-none flex-col gap-3">
        {sheet.changed.map((compared) => {
          const before = value(sheet.before, compared);
          return (
            <li key={compared} className={`${panel} flex flex-col gap-2`}>
              <p className="font-medium">{COMPARED[compared]}</p>
              {before === null ? (
                <p>{texts.notShown}</p>
              ) : (
                <Rows
                  rows={[
                    [texts.before, before],
                    [texts.after, value(sheet.after, compared)],
                  ]}
                />
              )}
            </li>
          );
        })}
      </ul>
      {sheet.shared_by > 0 && sheet.changed.some((each) => each.startsWith("source_")) && (
        <p>{texts.sharedBy(sheet.shared_by)}</p>
      )}
    </Section>
  );
}

function Proposal({ sheet }: { sheet: ImportSheet }) {
  const { after } = sheet;
  const rows: [string, ReactNode][] = [
    [
      COMPARED.person,
      <Link key="person" href={`/personne/${after.person.id}`} className={link}>
        {after.person.name}
      </Link>,
    ],
  ];
  // The words of a correction are read among its changes, once.
  if (!sheet.changed.includes("text")) {
    rows.push([COMPARED.text, <Words key="text" side={after} />]);
  }
  rows.push(
    [COMPARED.spoken_at, value(after, "spoken_at")],
    [COMPARED.source_title, value(after, "source_title")],
    [COMPARED.source_url, value(after, "source_url")],
    [COMPARED.source_publisher, value(after, "source_publisher")],
    [COMPARED.source_licence, value(after, "source_licence")],
  );
  return (
    <section className={`${panel} flex flex-col gap-3`}>
      <h2 className="text-xl font-semibold">{texts.proposal}</h2>
      <Rows rows={rows} />
    </section>
  );
}

function approved(sheet: ImportSheet, statementId: string): Outcome {
  if (sheet.kind === "source_change") return { kind: "source-updated" };
  return sheet.hidden ? { kind: "still-hidden" } : { kind: "published", statementId };
}

/** One entry an import held, by the id of its contribution. */
export function ModerationImport({ contributionId }: { contributionId: string }) {
  const inBrowser = useInBrowser();
  const [state, setState] = useState<State>({ kind: "loading" });
  const [round, setRound] = useState(0);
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
    getImportSheet(contributionId, controller.signal).then(
      (sheet) => {
        setState({ kind: "ready", sheet });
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
          kept && current.kind === "ready" && current.sheet.id === contributionId ? current : next,
        );
        setStale(kept);
      },
    );
    return () => {
      controller.abort();
      setAttested(new Set()); // what was attested was about the entry as it was read
    };
  }, [contributionId, round]);

  function attest(attestation: Attestation, checked: boolean): void {
    setAttested((current) => {
      const next = new Set(current);
      if (checked) next.add(attestation);
      else next.delete(attestation);
      return next;
    });
  }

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
      setError(shared.refused);
    } else {
      setError(shared.failed);
    }
  }

  async function decide(action: "approve" | "reject", sheet: ImportSheet): Promise<void> {
    if (sending !== null) return;
    setOutcome(null);
    if (facts.trim() === "" || ground.trim() === "") {
      setError(shared.missingReasons);
      return;
    }
    if (action === "approve" && sheet.needs.some((need) => !attested.has(need))) {
      setError(shared.missingAttestations);
      return;
    }
    setError(null);
    setSending(action);
    try {
      if (action === "approve") {
        const decided = await approveImport(contributionId, {
          facts,
          ground,
          seen: sheet.seen,
          attestations: sheet.needs,
        });
        setOutcome(approved(sheet, decided.statement_id));
      } else {
        await rejectImport(contributionId, { facts, ground });
        setOutcome({ kind: sheet.kind === "new_statement" ? "refused-new" : "refused-change" });
      }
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
  if (state.kind !== "ready") return <ModerationRefused failure={state} />;

  const { sheet } = state;
  const waiting = sheet.status === "awaiting_review";
  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-col gap-1">
        <p role="status">
          <strong className="text-lg font-semibold">
            {fr.contribution.statuses[sheet.status]}
          </strong>
        </p>
        <p className={muted}>{imports.heldBy(sheet.bot_handle, formatDay(sheet.created_at))}</p>
        {waiting && <p>{imports.heldFor[sheet.held_for]}</p>}
        {waiting && <p className="font-medium">{texts.kinds[sheet.kind]}</p>}
        {waiting && sheet.hidden && <p className="font-medium">{texts.hidden}</p>}
      </div>
      {stale && (
        <p role="alert" className="font-medium">
          {texts.reloadFailed}
        </p>
      )}
      {outcome !== null && (
        <div role="status" className="flex flex-col gap-1 font-medium">
          <p>{OUTCOMES[outcome.kind]}</p>
          {outcome.kind === "published" && (
            <p>
              <Link href={`/parole/${outcome.statementId}`} className={link}>
                {shared.seePublished}
              </Link>
            </p>
          )}
        </div>
      )}
      {waiting && <Changes sheet={sheet} />}
      <Proposal sheet={waiting ? sheet : { ...sheet, changed: [] }} />
      <Decisions decisions={sheet.decisions} />
      {!waiting ? (
        <p className="font-medium">{texts.notWaiting}</p>
      ) : (
        <Section title={shared.decide}>
          {sheet.refusal !== null ? (
            <p role="note" className="font-medium">
              {texts.refusals[sheet.refusal]}
            </p>
          ) : (
            sheet.needs.length > 0 && (
              <fieldset className="flex flex-col gap-2">
                <legend className="font-medium">{shared.attest}</legend>
                {sheet.needs.map((need) => (
                  <label key={need} className="flex items-start gap-2">
                    <input
                      type="checkbox"
                      className="mt-1"
                      checked={attested.has(need)}
                      onChange={(event) => attest(need, event.target.checked)}
                    />
                    <span>{ATTESTATIONS[need]}</span>
                  </label>
                ))}
              </fieldset>
            )
          )}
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
            {sheet.refusal === null && (
              <button
                type="button"
                className={button}
                aria-disabled={sending !== null}
                onClick={() => void decide("approve", sheet)}
              >
                {sending === "approve" ? shared.approving : shared.approve}
              </button>
            )}
            <button
              type="button"
              className={quietButton}
              aria-disabled={sending !== null}
              onClick={() => void decide("reject", sheet)}
            >
              {sending === "reject" ? shared.rejecting : shared.reject}
            </button>
          </div>
        </Section>
      )}
      <p>
        <Link href="/moderation" className={link}>
          {shared.back}
        </Link>
      </p>
    </div>
  );
}
