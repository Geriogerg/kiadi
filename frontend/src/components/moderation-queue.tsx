"use client";

// The moderation queue (S25): the contributions the checks held for a person, oldest first,
// each with the codes of the checks that held it. Read with the session cookie of a moderator:
// the page itself is static.
import Link from "next/link";
import { useEffect, useState } from "react";
import { fr } from "@/i18n/fr";
import { formatDay } from "@/lib/format";
import { codeInWords, moderationFailure, type ModerationFailure } from "@/lib/moderation";
import { listHeldContributions, type HeldItem } from "@/lib/paroles";
import { setSession } from "@/lib/session";
import { NoScript, useInBrowser } from "@/components/intake";
import { ModerationRefused } from "@/components/moderation-refused";
import { link, muted, panel, quietButton } from "@/components/styles";

const { queue } = fr.moderation;
// The words of a proposal, as long as the list shows them.
const EXCERPT_MAX_CHARS = 200;

type State =
  | { kind: "loading" }
  | ModerationFailure
  | { kind: "ready"; items: HeldItem[]; next: string | null; imports: number; replies: number };

function excerpt(text: string): string {
  return text.length <= EXCERPT_MAX_CHARS ? text : `${text.slice(0, EXCERPT_MAX_CHARS).trimEnd()}…`;
}

function Item({ item }: { item: HeldItem }) {
  return (
    <li className={`${panel} flex flex-col gap-2`}>
      <Link href={`/moderation/contribution/${item.id}`} className={`${link} font-medium`}>
        {item.person === null ? queue.statementNoPerson : queue.statement(item.person.name)}
      </Link>
      <p className={muted}>
        {queue.proposedOn(formatDay(item.created_at))} {queue.by(item.contributor_handle)}
      </p>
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

export function ModerationQueue() {
  const inBrowser = useInBrowser();
  const [state, setState] = useState<State>({ kind: "loading" });
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreFailed, setMoreFailed] = useState(false);

  useEffect(() => {
    let current = true;
    listHeldContributions().then(
      (page) => {
        if (!current) return;
        setState({
          kind: "ready",
          items: page.items,
          next: page.next_cursor,
          imports: page.held_imports,
          replies: page.waiting_replies,
        });
      },
      (caught: unknown) => {
        if (!current) return;
        const next = moderationFailure(caught, queue.error);
        if (next.kind === "signed-out") setSession(null);
        setState(next);
      },
    );
    return () => {
      current = false;
    };
  }, []);

  async function more(cursor: string): Promise<void> {
    if (loadingMore) return;
    setLoadingMore(true);
    setMoreFailed(false);
    try {
      const page = await listHeldContributions(cursor);
      setState((shown) =>
        shown.kind === "ready"
          ? { ...shown, items: [...shown.items, ...page.items], next: page.next_cursor }
          : shown,
      );
    } catch (caught) {
      const next = moderationFailure(caught, queue.error);
      if (next.kind === "signed-out" || next.kind === "forbidden") {
        if (next.kind === "signed-out") setSession(null);
        setState(next);
      } else {
        setMoreFailed(true);
      }
    } finally {
      setLoadingMore(false);
    }
  }

  if (!inBrowser) return <NoScript />;
  if (state.kind === "loading") return <p className={muted}>{queue.loading}</p>;
  if (state.kind !== "ready") return <ModerationRefused failure={state} />;
  const { next } = state;
  return (
    <div className="flex flex-col gap-6">
      <p>{queue.intro}</p>
      {state.items.length === 0 ? (
        <p>{queue.empty}</p>
      ) : (
        <ul aria-label={queue.title} className="flex list-none flex-col gap-4">
          {state.items.map((item) => (
            <Item key={item.id} item={item} />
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
      {(state.imports > 0 || state.replies > 0) && (
        <div className={muted}>
          {state.imports > 0 && <p>{queue.heldImports(state.imports)}</p>}
          {state.replies > 0 && <p>{queue.waitingReplies(state.replies)}</p>}
        </div>
      )}
    </div>
  );
}
