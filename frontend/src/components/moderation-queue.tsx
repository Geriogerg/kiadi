"use client";

// The moderation queue (S25): the contributions the checks held for a person, oldest first,
// each with the codes of the checks that held it; then the persons contributors proposed, each
// with the Wikidata item it names. Read with the session cookie of a moderator: the page itself
// is static.
import Link from "next/link";
import { Fragment, useEffect, useId, useState, type ReactNode } from "react";
import { fr } from "@/i18n/fr";
import { formatDay } from "@/lib/format";
import { codeInWords, moderationFailure, type ModerationFailure } from "@/lib/moderation";
import {
  listHeldContributions,
  listProposedPersons,
  type HeldItem,
  type HeldQueue,
  type ProposedPerson,
  type ProposedPersonQueue,
} from "@/lib/paroles";
import { setSession } from "@/lib/session";
import { NoScript, useInBrowser } from "@/components/intake";
import { ModerationRefused } from "@/components/moderation-refused";
import { link, muted, panel, quietButton } from "@/components/styles";

const { queue, persons } = fr.moderation;
// The words of a proposal, as long as the list shows them.
const EXCERPT_MAX_CHARS = 200;

type State =
  | { kind: "loading" }
  | ModerationFailure
  // `read`: which reading of the queue this is. Next shows a page it kept hidden again, and the
  // queue is read again then: each list starts over from what the new reading found.
  | { kind: "ready"; held: HeldQueue; proposed: ProposedPersonQueue; read: number };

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

/**
 * A list read page by page: the first page comes with the others, the next ones when asked. A
 * next page the account may no longer read takes the place of the whole queue (`onRefused`).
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

export function ModerationQueue() {
  const id = useId();
  const inBrowser = useInBrowser();
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    let current = true;
    Promise.all([listHeldContributions(), listProposedPersons()]).then(
      ([held, proposed]) => {
        if (current) {
          setState((before) => ({
            kind: "ready",
            held,
            proposed,
            read: before.kind === "ready" ? before.read + 1 : 0,
          }));
        }
      },
      (caught: unknown) => {
        if (!current) return;
        refused(moderationFailure(caught, queue.error));
      },
    );
    return () => {
      current = false;
    };
  }, []);

  function refused(failure: ModerationFailure): void {
    if (failure.kind === "signed-out") setSession(null);
    setState(failure);
  }

  if (!inBrowser) return <NoScript />;
  if (state.kind === "loading") return <p className={muted}>{queue.loading}</p>;
  if (state.kind !== "ready") return <ModerationRefused failure={state} />;
  const { held, proposed, read } = state;
  return (
    <div className="flex flex-col gap-10">
      <section aria-labelledby={`${id}-held`} className="flex flex-col gap-6">
        <h2 id={`${id}-held`} className="text-xl font-semibold">
          {queue.title}
        </h2>
        <p>{queue.intro}</p>
        <Pages
          key={read}
          label={queue.title}
          empty={queue.empty}
          first={held}
          load={listHeldContributions}
          onRefused={refused}
          render={(item) => <Item item={item} />}
        />
        {(held.held_imports > 0 || held.waiting_replies > 0) && (
          <div className={muted}>
            {held.held_imports > 0 && <p>{queue.heldImports(held.held_imports)}</p>}
            {held.waiting_replies > 0 && <p>{queue.waitingReplies(held.waiting_replies)}</p>}
          </div>
        )}
      </section>
      <section aria-labelledby={`${id}-persons`} className="flex flex-col gap-6">
        <h2 id={`${id}-persons`} className="text-xl font-semibold">
          {persons.title}
        </h2>
        <p>{persons.intro}</p>
        <Pages
          key={read}
          label={persons.title}
          empty={persons.empty}
          first={proposed}
          load={listProposedPersons}
          onRefused={refused}
          render={(item) => <PersonItem item={item} />}
        />
      </section>
    </div>
  );
}
