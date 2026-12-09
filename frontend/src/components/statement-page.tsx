"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";
import { fr } from "@/i18n/fr";
import {
  ApiError,
  getStatement,
  getStatementRevisions,
  type Revision,
  type Statement,
} from "@/lib/paroles";
import { RevisionHistory } from "@/components/revision-history";
import { StatementView } from "@/components/statement-view";
import { link, muted } from "@/components/styles";
import { passageAnchor } from "@/components/summary-block";

type State =
  | { kind: "loading" }
  | { kind: "missing" }
  | { kind: "error" }
  | { kind: "loaded"; statement: Statement; target: string | null };

type History = { kind: "loading" } | { kind: "error" } | { kind: "loaded"; revisions: Revision[] };

const ANCHOR = passageAnchor("");

/** The passage the address points to (`#passage-<id>`), as a search result links to it. */
function targetPassage(): string | null {
  const anchor = decodeURIComponent(window.location.hash.slice(1));
  return anchor.startsWith(ANCHOR) && anchor.length > ANCHOR.length
    ? anchor.slice(ANCHOR.length)
    : null;
}

/**
 * The page of one statement, by its id: the statement first, then its history. A statement that
 * is hidden, unknown, or of a person no longer shown reads as "not public" (roadmap S13).
 */
export function StatementPage({ statementId }: { statementId: string }) {
  const historyTitleId = useId();
  const [state, setState] = useState<State>({ kind: "loading" });
  const [history, setHistory] = useState<History>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;

    async function run() {
      let statement: Statement;
      try {
        statement = await getStatement(statementId, signal);
      } catch (error) {
        if (signal.aborted) return;
        const status = error instanceof ApiError ? error.status : 0;
        setState({ kind: status === 404 || status === 422 ? "missing" : "error" });
        return;
      }
      setState({ kind: "loaded", statement, target: targetPassage() });
      try {
        const revisions = await getStatementRevisions(statementId, signal);
        setHistory({ kind: "loaded", revisions });
      } catch {
        if (!signal.aborted) setHistory({ kind: "error" });
      }
    }

    void run();
    return () => controller.abort();
  }, [statementId]);

  const target = state.kind === "loaded" ? state.target : null;
  const view = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // The passage exists only once the statement is loaded: the browser could not go to it.
    // Looked up inside this page: the page one came from stays in the document, hidden, and a
    // search result holds a card with the same anchor.
    if (target === null) return;
    const passage = view.current?.querySelector("[aria-current='true']");
    if (passage && typeof passage.scrollIntoView === "function") {
      passage.scrollIntoView({ block: "center" });
    }
  }, [target]);

  if (state.kind === "loading") return <p role="status">{fr.statement.loading}</p>;
  if (state.kind !== "loaded") {
    return (
      <>
        <h1 className="text-3xl font-semibold tracking-tight">{fr.statement.title}</h1>
        <p role="alert">{state.kind === "missing" ? fr.statement.notFound : fr.statement.error}</p>
        <p>
          <Link href="/recherche" className={link}>
            {fr.statement.backToSearch}
          </Link>
        </p>
      </>
    );
  }
  return (
    <div ref={view}>
      <StatementView statement={state.statement} target={state.target}>
        <section aria-labelledby={historyTitleId} className="flex flex-col gap-3">
          <h2 id={historyTitleId} className="text-xl font-semibold">
            {fr.statement.historyTitle}
          </h2>
          {history.kind === "loading" && <p className={muted}>{fr.statement.historyLoading}</p>}
          {history.kind === "error" && <p role="alert">{fr.statement.historyError}</p>}
          {history.kind === "loaded" && <RevisionHistory revisions={history.revisions} />}
        </section>
      </StatementView>
    </div>
  );
}
