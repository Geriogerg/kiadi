"use client";

import Link from "next/link";
import { useEffect, useReducer, useState } from "react";
import { fr } from "@/i18n/fr";
import { claimReducer, INITIAL, needsStream, type ClaimState } from "@/lib/claim-state";
import { ApiError, getClaim, getPerson, streamClaim, type PersonDetail } from "@/lib/paroles";
import { ConclusionBlock } from "@/components/conclusion-block";
import { StanceColumns } from "@/components/stance-columns";
import { link, muted } from "@/components/styles";
import { SummaryBlock } from "@/components/summary-block";
import { TransparencyStats } from "@/components/transparency-stats";

function minutes(seconds: number | null): number {
  return Math.ceil((seconds ?? 60) / 60);
}

function progressText(state: ClaimState): string {
  if (state.status === "loading") return fr.result.loading;
  if (state.status === "streaming") {
    const progress = state.progress ?? { classified: 0, total: state.passages.length };
    return fr.result.progress(progress.classified, progress.total);
  }
  return state.stats === null ? "" : fr.result.progressDone(state.stats.examined);
}

function alertText(state: ClaimState): string | null {
  if (state.unreadable === "not_found") return fr.result.notFound;
  if (state.unreadable === "unavailable") return fr.result.unavailable;
  if (state.unreadable === "network") return fr.search.errors.network;
  if (state.streamError !== null) return fr.result.streamErrors[state.streamError];
  if (state.notice === "method_changed") return fr.result.methodChanged;
  if (state.notice === "rate_limited") return fr.result.rateLimited(minutes(state.retryAfterS));
  if (state.notice === "unavailable") return fr.result.unavailable;
  return null;
}

/**
 * The result of a search, by its opaque id (the share link): the stored result first, then the
 * stream of what is left to classify. Nothing is computed here: labels, conclusion and summary
 * are shown as the API gives them.
 */
export function ClaimResult({ queryId }: { queryId: string }) {
  const [state, dispatch] = useReducer(claimReducer, INITIAL);
  // `undefined`: not known yet; `null`: the person is no longer shown.
  const [person, setPerson] = useState<PersonDetail | null | undefined>(undefined);

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;

    async function run() {
      let stored;
      try {
        stored = await getClaim(queryId, signal);
      } catch (error) {
        if (signal.aborted) return;
        const status = error instanceof ApiError ? error.status : 0;
        const reason =
          status === 404 || status === 422
            ? "not_found"
            : status === 503
              ? "unavailable"
              : "network";
        dispatch({ type: "unreadable", reason });
        return;
      }
      dispatch({ type: "stored", result: stored });
      getPerson(stored.person_id, signal).then(
        (found) => setPerson(found),
        () => {
          if (!signal.aborted) setPerson(null);
        },
      );
      if (!needsStream(stored)) return;
      let ended = false;
      try {
        for await (const event of streamClaim(queryId, signal)) {
          if (signal.aborted) return;
          ended = event.event === "done" || event.event === "error";
          dispatch({ type: "event", event });
        }
      } catch (error) {
        if (signal.aborted) return;
        const status = error instanceof ApiError ? error.status : 0;
        if (status === 409) dispatch({ type: "refused", reason: "method_changed" });
        else if (status === 429) {
          const retryAfterS = error instanceof ApiError ? error.retryAfterS : null;
          dispatch({ type: "refused", reason: "rate_limited", retryAfterS });
        } else if (status === 503) dispatch({ type: "refused", reason: "unavailable" });
        else if (status === 404) dispatch({ type: "unreadable", reason: "not_found" });
        else dispatch({ type: "refused", reason: "connection" });
        return;
      }
      // A stream that ends without `done` nor `error` was cut on its way.
      if (!ended && !signal.aborted) dispatch({ type: "refused", reason: "connection" });
    }

    void run();
    return () => controller.abort();
  }, [queryId]);

  const alert = alertText(state);
  const shown = state.status !== "loading" && state.status !== "unreadable";
  const failed = state.status === "failed";
  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-col gap-3">
        <h1 className="font-sans text-sm font-semibold text-muted">{fr.result.title}</h1>
        {shown && (
          <dl className="flex flex-col gap-1">
            <div>
              <dt className="sr-only">{fr.result.personLabel}</dt>
              <dd>
                {person === undefined && fr.result.personLoading}
                {person === null && fr.result.personUnknown}
                {person && (
                  <>
                    <Link
                      href={`/personne/${encodeURIComponent(person.id)}`}
                      className={`${link} font-semibold`}
                    >
                      {person.display_name}
                    </Link>
                    {person.party !== null && (
                      <span className={muted}>
                        {fr.separator}
                        {person.party.label}
                      </span>
                    )}
                  </>
                )}
              </dd>
            </div>
            <div>
              <dt className="sr-only">{fr.result.hypothesisLabel}</dt>
              <dd className="font-serif text-3xl font-medium tracking-tight [overflow-wrap:anywhere] sm:text-4xl">
                {fr.result.hypothesisQuoted(state.hypothesis ?? "")}
              </dd>
            </div>
          </dl>
        )}
        <p role="status" className={muted}>
          {progressText(state)}
        </p>
        {alert !== null && (
          <p role="alert" className="rounded-sm border border-control p-3 font-medium">
            {alert}
          </p>
        )}
        <p>
          <Link href="/" className={link}>
            {fr.result.newSearch}
          </Link>
        </p>
      </header>
      {shown && (
        <>
          {!(failed && state.conclusion === undefined) && (
            <ConclusionBlock conclusion={state.conclusion} />
          )}
          {/* A summary not stored is awaited only while the stream runs: refused or failed, it
              will not come (ADR-0030: none is written since S32). */}
          {state.withSummary && (state.summary !== null || state.status === "streaming") && (
            <SummaryBlock summary={state.summary} passages={state.passages} />
          )}
          <StanceColumns passages={state.passages} queryId={queryId} />
          <TransparencyStats stats={state.stats} methodVersion={state.methodVersion} />
        </>
      )}
    </div>
  );
}
