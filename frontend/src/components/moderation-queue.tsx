"use client";

// The moderation queue (S25): the contributions the checks held for a person, oldest first,
// each with the codes of the checks that held it; then the persons contributors proposed, each
// with the Wikidata item it names; then the appeals of hidden statements (S25c). Each list loads
// and fails on its own (Q7); only a session that ended, or an account no longer a moderator's,
// takes the place of the whole queue. Read with the session cookie of a moderator: the page
// itself is static.
import Link from "next/link";
import { Fragment, useCallback, useEffect, useId, useState, type ReactNode } from "react";
import { fr } from "@/i18n/fr";
import { formatDay } from "@/lib/format";
import { codeInWords, moderationFailure, type ModerationFailure } from "@/lib/moderation";
import {
  listHeldContributions,
  listProposedPersons,
  listStatementAppeals,
  type HeldItem,
  type HeldQueue,
  type ProposedPerson,
  type StatementAppeal,
} from "@/lib/paroles";
import { setSession } from "@/lib/session";
import { NoScript, useInBrowser } from "@/components/intake";
import { ModerationRefused } from "@/components/moderation-refused";
import { link, muted, panel, quietButton } from "@/components/styles";

const { queue, persons, appeals } = fr.moderation;
// The words of a proposal, as long as the list shows them.
const EXCERPT_MAX_CHARS = 200;

type Page<T> = { items: T[]; next_cursor: string | null };

type ListState<P> =
  | { kind: "loading" }
  | { kind: "failed"; message: string }
  // `read`: which reading of the list this is. Next shows a page it kept hidden again, and the
  // list is read again then: it starts over from what the new reading found.
  | { kind: "ready"; first: P; read: number };

function excerpt(text: string): string {
  return text.length <= EXCERPT_MAX_CHARS ? text : `${text.slice(0, EXCERPT_MAX_CHARS).trimEnd()}…`;
}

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

/**
 * A list read page by page: the next pages when asked. A next page the account may no longer
 * read takes the place of the whole queue (`onRefused`).
 */
function Pages<T extends { id: string }>({
  label,
  empty,
  first,
  load,
  onRefused,
  render,
}: {
  label: string;
  empty: string;
  first: { items: T[]; next_cursor: string | null };
  load: (cursor: string) => Promise<{ items: T[]; next_cursor: string | null }>;
  onRefused: (failure: ModerationFailure) => void;
  render: (item: T) => ReactNode;
}) {
  const [items, setItems] = useState(first.items);
  const [next, setNext] = useState(first.next_cursor);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreFailed, setMoreFailed] = useState(false);

  async function more(cursor: string): Promise<void> {
    if (loadingMore) return;
    setLoadingMore(true);
    setMoreFailed(false);
    try {
      const page = await load(cursor);
      setItems((shown) => [...shown, ...page.items]);
      setNext(page.next_cursor);
    } catch (caught) {
      const failure = moderationFailure(caught, queue.error);
      if (failure.kind === "signed-out" || failure.kind === "forbidden") onRefused(failure);
      else setMoreFailed(true);
    } finally {
      setLoadingMore(false);
    }
  }

  return (
    <>
      {items.length === 0 ? (
        <p>{empty}</p>
      ) : (
        <ul aria-label={label} className="flex list-none flex-col gap-4">
          {items.map((item) => (
            <Fragment key={item.id}>{render(item)}</Fragment>
          ))}
        </ul>
      )}
      {moreFailed && <p role="alert">{queue.moreError}</p>}
      {next !== null && (
        <div>
          <button
            type="button"
            className={quietButton}
            aria-disabled={loadingMore}
            onClick={() => void more(next)}
          >
            {loadingMore ? queue.loadingMore : queue.more}
          </button>
        </div>
      )}
    </>
  );
}

/**
 * One list of the queue, under its title: it reads its first page itself, and says on its own
 * why it cannot be shown. A session that ended, or an account no longer a moderator's, takes the
 * place of the whole queue (`onRefused`).
 */
function List<T extends { id: string }, P extends Page<T>>({
  title,
  intro,
  loading,
  error,
  empty,
  load,
  onRefused,
  render,
  footer,
}: {
  title: string;
  intro: string;
  loading: string;
  error: string;
  empty: string;
  load: (cursor?: string | null) => Promise<P>;
  onRefused: (failure: ModerationFailure) => void;
  render: (item: T) => ReactNode;
  footer?: (first: P) => ReactNode;
}) {
  const id = useId();
  const [state, setState] = useState<ListState<P>>({ kind: "loading" });

  // Run again when the page is shown again (Next keeps it, hidden, cacheComponents).
  useEffect(() => {
    let current = true;
    load().then(
      (first) => {
        if (!current) return;
        setState((before) => ({
          kind: "ready",
          first,
          read: before.kind === "ready" ? before.read + 1 : 0,
        }));
      },
      (caught: unknown) => {
        if (!current) return;
        const failure = moderationFailure(caught, error);
        if (failure.kind === "signed-out" || failure.kind === "forbidden") onRefused(failure);
        else
          setState({
            kind: "failed",
            message: failure.kind === "failed" ? failure.message : error,
          });
      },
    );
    return () => {
      current = false;
    };
  }, [load, error, onRefused]);

  return (
    <section aria-labelledby={`${id}-title`} className="flex flex-col gap-6">
      <h2 id={`${id}-title`} className="text-xl font-semibold">
        {title}
      </h2>
      <p>{intro}</p>
      {state.kind === "loading" && <p className={muted}>{loading}</p>}
      {state.kind === "failed" && <p role="alert">{state.message}</p>}
      {state.kind === "ready" && (
        <>
          <Pages
            key={state.read}
            label={title}
            empty={empty}
            first={state.first}
            load={load}
            onRefused={onRefused}
            render={render}
          />
          {footer?.(state.first)}
        </>
      )}
    </section>
  );
}

function NotShown({ held }: { held: HeldQueue }) {
  if (held.held_imports === 0 && held.waiting_replies === 0) return null;
  return (
    <div className={muted}>
      {held.held_imports > 0 && <p>{queue.heldImports(held.held_imports)}</p>}
      {held.waiting_replies > 0 && <p>{queue.waitingReplies(held.waiting_replies)}</p>}
    </div>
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
      <List<HeldItem, HeldQueue>
        title={queue.title}
        intro={queue.intro}
        loading={queue.loading}
        error={queue.error}
        empty={queue.empty}
        load={listHeldContributions}
        onRefused={refused}
        render={(item) => <Item item={item} />}
        footer={(first) => <NotShown held={first} />}
      />
      <List
        title={persons.title}
        intro={persons.intro}
        loading={persons.loading}
        error={persons.error}
        empty={persons.empty}
        load={listProposedPersons}
        onRefused={refused}
        render={(item: ProposedPerson) => <PersonItem item={item} />}
      />
      <List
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
