"use client";

// The moderation queue (S25): what waits in each section, counted, with the pages of the reports
// and the feedback (S25c); the contributions the checks held for a person, oldest first, each
// with the codes of the checks that held it; then the batches of entries that wait (S37), each
// with how many of its sampled lines their pages contradicted; then the entries the imports held
// (S35b), each with what an approval would do; then the persons contributors
// proposed, each with the Wikidata item it names; then the appeals of hidden statements (S25c). The counts and each
// list load and fail on their own (Q7); only a session that ended, or an account no longer a
// moderator's, takes the place of the whole queue. Read with the session cookie of a moderator:
// the page itself is static.
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { fr } from "@/i18n/fr";
import { formatDay } from "@/lib/format";
import { codeInWords, moderationFailure, type ModerationFailure } from "@/lib/moderation";
import {
  listBatches,
  listHeldContributions,
  listHeldImports,
  listProposedPersons,
  listStatementAppeals,
  moderationCounts,
  type BatchItem,
  type DeskCounts,
  type HeldItem,
  type HeldQueue,
  type ImportItem,
  type ProposedPerson,
  type StatementAppeal,
} from "@/lib/paroles";
import { setSession } from "@/lib/session";
import { NoScript, useInBrowser } from "@/components/intake";
import { excerpt, ModerationList } from "@/components/moderation-lists";
import { ModerationRefused } from "@/components/moderation-refused";
import { link, muted, panel } from "@/components/styles";

const { queue, persons, appeals, summary, batches, imports } = fr.moderation;

function Proposed({ handle, createdAt }: { handle: string; createdAt: string }) {
  return (
    <p className={muted}>
      {queue.proposedOn(formatDay(createdAt))} {queue.by(handle)}
    </p>
  );
}

function Item({ item }: { item: HeldItem }) {
  return (
    <li className={`${panel} flex flex-col gap-2`}>
      <Link href={`/moderation/contribution/${item.id}`} className={`${link} font-medium`}>
        {item.person === null ? queue.statementNoPerson : queue.statement(item.person.name)}
      </Link>
      <Proposed handle={item.contributor_handle} createdAt={item.created_at} />
      {item.appealed && <p className="font-medium">{queue.appealed}</p>}
      {item.account_deleted && <p className="font-medium">{queue.accountDeleted}</p>}
      <blockquote className="border-l-4 border-border pl-3 [overflow-wrap:anywhere]">
        {excerpt(item.text)}
      </blockquote>
      <div>
        <p className="font-medium">{queue.heldFor}</p>
        <ul className="list-disc pl-6">
          {item.held_for.map((code) => (
            <li key={code}>{codeInWords(code)}</li>
          ))}
        </ul>
      </div>
    </li>
  );
}

function BatchEntry({ item }: { item: BatchItem }) {
  return (
    <li className={`${panel} flex flex-col gap-2`}>
      <Link href={`/moderation/lot/${item.id}`} className={`${link} font-medium`}>
        {batches.batch(item.entries)}
      </Link>
      <Proposed handle={item.importer_handle} createdAt={item.created_at} />
      {item.appealed && <p className="font-medium">{queue.appealed}</p>}
      {item.account_deleted && <p className="font-medium">{queue.accountDeleted}</p>}
      {item.contradicted > 0 && (
        <p className="font-medium">{batches.contradicted(item.contradicted)}</p>
      )}
    </li>
  );
}

function ImportEntry({ item }: { item: ImportItem }) {
  return (
    <li className={`${panel} flex flex-col gap-2`}>
      <Link href={`/moderation/import/${item.id}`} className={`${link} font-medium`}>
        {imports.item(item.kind, item.person.name)}
      </Link>
      <p className={muted}>{imports.heldBy(item.bot_handle, formatDay(item.created_at))}</p>
      <blockquote className="border-l-4 border-border pl-3 [overflow-wrap:anywhere]">
        {excerpt(item.text)}
      </blockquote>
      <p>{imports.heldFor[item.held_for]}</p>
    </li>
  );
}

function PersonItem({ item }: { item: ProposedPerson }) {
  const { proposed_person: proposal } = item;
  return (
    <li className={`${panel} flex flex-col gap-2`}>
      <Link href={`/moderation/personne/${item.id}`} className={`${link} font-medium`}>
        {persons.name(proposal.name)}
      </Link>
      <Proposed handle={item.contributor_handle} createdAt={item.created_at} />
      {item.appealed && <p className="font-medium">{queue.appealed}</p>}
      {item.account_deleted && <p className="font-medium">{queue.accountDeleted}</p>}
      <p className="[overflow-wrap:anywhere]">{proposal.public_role}</p>
      <p>{proposal.wikidata_qid === null ? persons.noQid : persons.qid(proposal.wikidata_qid)}</p>
      {item.known !== null && <p className="font-medium">{persons.known(item.known.name)}</p>}
    </li>
  );
}

function AppealItem({ item }: { item: StatementAppeal }) {
  return (
    <li className={`${panel} flex flex-col gap-2`}>
      <Link href={`/moderation/recours/${item.id}`} className={`${link} font-medium`}>
        {item.person_name === null
          ? appeals.statementNoPerson
          : appeals.statement(item.person_name)}
      </Link>
      <p className={muted}>
        {item.contested.decided_at !== null &&
          `${appeals.hiddenOn(formatDay(item.contested.decided_at))} `}
        {appeals.sentOn(formatDay(item.created_at))}
      </p>
      <blockquote
        lang={item.statement.language}
        className="border-l-4 border-border pl-3 [overflow-wrap:anywhere]"
      >
        {excerpt(item.statement.text)}
      </blockquote>
    </li>
  );
}

type CountsState =
  { kind: "loading" } | { kind: "failed"; message: string } | { kind: "ready"; counts: DeskCounts };

/**
 * What waits in each section, counted, with the pages of the reports and the feedback (always
 * linked: they are reached from here only). The requests for a right of reply are not decided on
 * the site yet: said only when some wait.
 */
function Summary({ onRefused }: { onRefused: (failure: ModerationFailure) => void }) {
  const [state, setState] = useState<CountsState>({ kind: "loading" });

  // Run again when the page is shown again (Next keeps it, hidden, cacheComponents).
  useEffect(() => {
    let current = true;
    moderationCounts().then(
      (counts) => {
        if (current) setState({ kind: "ready", counts });
      },
      (caught: unknown) => {
        if (!current) return;
        const failure = moderationFailure(caught, summary.error);
        if (failure.kind === "signed-out" || failure.kind === "forbidden") onRefused(failure);
        else setState({ kind: "failed", message: summary.error });
      },
    );
    return () => {
      current = false;
    };
  }, [onRefused]);

  if (state.kind === "loading") return <p className={muted}>{summary.loading}</p>;
  if (state.kind === "failed") return <p role="alert">{state.message}</p>;
  const { counts } = state;
  return (
    <ul aria-label={summary.title} className={`${panel} flex list-none flex-col gap-1`}>
      <li>{summary.held(counts.held)}</li>
      <li>{summary.persons(counts.persons)}</li>
      <li>{summary.appeals(counts.statement_appeals)}</li>
      <li>{summary.batches(counts.batches)}</li>
      <li>{summary.imports(counts.held_imports)}</li>
      <li>
        <Link href="/moderation/signalements" className={link}>
          {summary.reports(counts.open_reports, counts.priority_reports)}
        </Link>
      </li>
      <li>
        <Link href="/moderation/retours" className={link}>
          {summary.feedback(counts.unreviewed_feedback)}
        </Link>
      </li>
      {counts.waiting_replies > 0 && (
        <li className={muted}>{queue.waitingReplies(counts.waiting_replies)}</li>
      )}
    </ul>
  );
}

export function ModerationQueue() {
  const inBrowser = useInBrowser();
  const [refusal, setRefusal] = useState<ModerationFailure | null>(null);

  const refused = useCallback((failure: ModerationFailure): void => {
    if (failure.kind === "signed-out") setSession(null);
    setRefusal(failure);
  }, []);

  if (!inBrowser) return <NoScript />;
  if (refusal !== null) return <ModerationRefused failure={refusal} />;
  return (
    <div className="flex flex-col gap-10">
      <Summary onRefused={refused} />
      <ModerationList<HeldItem, HeldQueue>
        title={queue.title}
        intro={queue.intro}
        loading={queue.loading}
        error={queue.error}
        empty={queue.empty}
        load={listHeldContributions}
        onRefused={refused}
        render={(item) => <Item item={item} />}
      />
      <ModerationList
        title={batches.title}
        intro={batches.intro}
        loading={batches.loading}
        error={batches.error}
        empty={batches.empty}
        load={listBatches}
        onRefused={refused}
        render={(item: BatchItem) => <BatchEntry item={item} />}
      />
      <ModerationList
        title={imports.title}
        intro={imports.intro}
        loading={imports.loading}
        error={imports.error}
        empty={imports.empty}
        load={listHeldImports}
        onRefused={refused}
        render={(item: ImportItem) => <ImportEntry item={item} />}
      />
      <ModerationList
        title={persons.title}
        intro={persons.intro}
        loading={persons.loading}
        error={persons.error}
        empty={persons.empty}
        load={listProposedPersons}
        onRefused={refused}
        render={(item: ProposedPerson) => <PersonItem item={item} />}
      />
      <ModerationList
        title={appeals.title}
        intro={appeals.intro}
        loading={appeals.loading}
        error={appeals.error}
        empty={appeals.empty}
        load={listStatementAppeals}
        onRefused={refused}
        render={(item: StatementAppeal) => <AppealItem item={item} />}
      />
    </div>
  );
}
