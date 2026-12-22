"use client";

// The lists of the moderators' desks (S25, S25c): each reads its first page itself and says on
// its own why it cannot be shown; the next pages when asked. A session that ended, or an account
// no longer a moderator's, takes the place of the whole page (`onRefused`).
import { Fragment, useEffect, useId, useState, type ReactNode } from "react";
import { fr } from "@/i18n/fr";
import { moderationFailure, type ModerationFailure } from "@/lib/moderation";
import { muted, quietButton } from "@/components/styles";

const { queue } = fr.moderation;
// The words a list shows of a statement or a proposal.
const EXCERPT_MAX_CHARS = 200;

export type Page<T> = { items: T[]; next_cursor: string | null };

type ListState<P> =
  | { kind: "loading" }
  | { kind: "failed"; message: string }
  // `read`: which reading of the list this is. Next shows a page it kept hidden again, and the
  // list is read again then: it starts over from what the new reading found.
  | { kind: "ready"; first: P; read: number };

/** The start of a long text, as a list shows it. */
export function excerpt(text: string): string {
  return text.length <= EXCERPT_MAX_CHARS ? text : `${text.slice(0, EXCERPT_MAX_CHARS).trimEnd()}…`;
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
export function ModerationList<T extends { id: string }, P extends Page<T>>({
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
