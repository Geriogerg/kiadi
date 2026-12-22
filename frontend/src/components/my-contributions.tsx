"use client";

// "Mes contributions" (roadmap S24): the account's proposals, newest first, each with where it
// is in its life; a page at a time. Read with the session cookie: the page itself is static.
import Link from "next/link";
import { useEffect, useState } from "react";
import { fr } from "@/i18n/fr";
import { formatDay } from "@/lib/format";
import { ApiError, listContributions, type Contribution } from "@/lib/paroles";
import { setSession } from "@/lib/session";
import { statusLabel } from "@/components/contribution-panel";
import { NoScript, useInBrowser } from "@/components/intake";
import { link, muted, panel, quietButton } from "@/components/styles";

const { contribution: texts } = fr;
const { mine } = texts;
// The words of a proposal, as long as the list shows them.
const EXCERPT_MAX_CHARS = 200;

type State =
  | { kind: "loading" }
  | { kind: "signed-out" }
  | { kind: "failed"; message: string }
  | { kind: "ready"; items: Contribution[]; next: string | null };

function failure(error: unknown): State {
  if (error instanceof ApiError && error.status === 401) return { kind: "signed-out" };
  const unavailable = error instanceof ApiError && error.status === 503;
  return { kind: "failed", message: unavailable ? mine.unavailable : mine.error };
}

function excerpt(text: string): string {
  return text.length <= EXCERPT_MAX_CHARS ? text : `${text.slice(0, EXCERPT_MAX_CHARS).trimEnd()}…`;
}

/** What the list names a contribution by: its person, the person proposed, or its batch. */
function title(contribution: Contribution): string {
  if (contribution.kind === "add_person") return mine.person(contribution.proposed_person.name);
  if (contribution.kind === "import_batch") return mine.batch(contribution.entries);
  if (contribution.person === null) return mine.statementNoPerson;
  return mine.statement(contribution.person.name);
}

function Item({ contribution }: { contribution: Contribution }) {
  return (
    <li className={`${panel} flex flex-col gap-2`}>
      <Link href={`/compte/contributions/${contribution.id}`} className={`${link} font-medium`}>
        {title(contribution)}
      </Link>
      <p className={muted}>
        <strong className="font-medium text-foreground">{statusLabel(contribution)}</strong>
        {fr.separator}
        {mine.proposedOn(formatDay(contribution.created_at))}
      </p>
      {contribution.kind === "add_statement" && (
        <blockquote
          lang={contribution.language}
          className="border-l-4 border-border pl-3 [overflow-wrap:anywhere]"
        >
          {excerpt(contribution.text)}
        </blockquote>
      )}
    </li>
  );
}

export function MyContributions() {
  const inBrowser = useInBrowser();
  const [state, setState] = useState<State>({ kind: "loading" });
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreFailed, setMoreFailed] = useState(false);

  useEffect(() => {
    let current = true;
    listContributions().then(
      (page) => {
        if (current) setState({ kind: "ready", items: page.items, next: page.next_cursor });
      },
      (caught: unknown) => {
        if (!current) return;
        const next = failure(caught);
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
      const page = await listContributions(cursor);
      setState((shown) =>
        shown.kind === "ready"
          ? { kind: "ready", items: [...shown.items, ...page.items], next: page.next_cursor }
          : shown,
      );
    } catch (caught) {
      const next = failure(caught);
      if (next.kind === "signed-out") {
        setSession(null);
        setState(next);
      } else {
        setMoreFailed(true);
      }
    } finally {
      setLoadingMore(false);
    }
  }

  if (!inBrowser) return <NoScript />;
  if (state.kind === "loading") return <p className={muted}>{mine.loading}</p>;
  if (state.kind === "signed-out") {
    return (
      <div className="flex flex-col gap-4">
        <p>{mine.signedOut}</p>
        <p>
          <Link href="/connexion" className={link}>
            {fr.account.nav.signIn}
          </Link>
        </p>
      </div>
    );
  }
  if (state.kind === "failed") return <p role="alert">{state.message}</p>;
  const actions = (
    <p className="flex flex-wrap gap-4">
      <Link href="/contribuer" className={link}>
        {mine.start}
      </Link>
      <Link href="/contribuer/personne" className={link}>
        {mine.proposePerson}
      </Link>
    </p>
  );
  if (state.items.length === 0) {
    return (
      <div className="flex flex-col gap-4">
        <p>{mine.empty}</p>
        {actions}
      </div>
    );
  }
  const { next } = state;
  return (
    <div className="flex flex-col gap-6">
      {actions}
      <ul aria-label={mine.title} className="flex list-none flex-col gap-4">
        {state.items.map((contribution) => (
          <Item key={contribution.id} contribution={contribution} />
        ))}
      </ul>
      {moreFailed && <p role="alert">{mine.moreError}</p>}
      {next !== null && (
        <div>
          <button
            type="button"
            className={quietButton}
            aria-disabled={loadingMore}
            onClick={() => void more(next)}
          >
            {loadingMore ? mine.loadingMore : mine.more}
          </button>
        </div>
      )}
    </div>
  );
}
