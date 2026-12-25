"use client";

import Link from "next/link";
import { useId, useState } from "react";
import { fr } from "@/i18n/fr";
import { cutEvidence } from "@/lib/evidence";
import { formatPercent, formatSpoken, isTweet, sourceHost, sourceKindLabel } from "@/lib/format";
import type { ClaimPassage } from "@/lib/paroles";
import { ContributorName } from "@/components/contributor-profile";
import { FeedbackForm } from "@/components/feedback-form";
import { PassageContext } from "@/components/passage-context";
import { MomentLine } from "@/components/recording-moment";
import { link, muted, quietButton } from "@/components/styles";
import { passageAnchor } from "@/components/summary-block";

/** The name of a source: its title, else "Tweet", else its publisher or its site. */
function sourceName(source: ClaimPassage["source"]): string {
  if (source.title !== null) return source.title;
  if (isTweet(source)) return sourceKindLabel(source);
  return source.publisher ?? sourceHost(source.url) ?? source.url;
}

/** What a reader needs to trust the words, on one line: when, where, how far verified, by whom. */
function Provenance({ passage }: { passage: ClaimPassage }) {
  return (
    <p className={muted}>
      {passage.spoken === null ? (
        <span>{fr.passage.dateUnknown}</span>
      ) : (
        <time dateTime={passage.spoken}>{formatSpoken(passage.spoken)}</time>
      )}
      {fr.separator}
      <a href={passage.source.url} rel="noopener noreferrer external" className={link}>
        {sourceName(passage.source)}
      </a>
      {fr.separator}
      <span>{fr.passage.verification[passage.verification_level]}</span>
      {passage.layer === "community" && (
        <>
          {fr.separator}
          <span>
            <ContributorName handle={passage.contributor} profile={passage.contributor_profile} />
          </span>
        </>
      )}
    </p>
  );
}

/** The rest of what is known: the kind, publisher and licence of the source, the confidence. */
function Details({ passage }: { passage: ClaimPassage }) {
  const { source, confidence } = passage;
  const details = [
    sourceKindLabel(source),
    source.publisher,
    source.license !== null ? fr.passage.sourceLicense(source.license) : null,
    confidence !== null ? fr.passage.confidence(formatPercent(confidence, { ratio: true })) : null,
  ].filter((item) => item !== null);
  return <p className="w-full text-sm">{details.join(fr.separator)}</p>;
}

/**
 * One passage of a search (S36): the person's own words first, in their language, with the
 * evidence of the label highlighted; then where they come from and how far they were verified
 * (ADR-0009, ADR-0010), always in sight. "Plus" opens the actions and the other details, which
 * stay in the page when it closes: nothing typed there is lost.
 */
export function PassageCard({ passage, queryId }: { passage: ClaimPassage; queryId: string }) {
  const headingId = useId();
  const moreId = useId();
  const [open, setOpen] = useState(false);
  const { before, evidence, after } = cutEvidence(passage.text, passage.evidence);
  return (
    <article
      id={passageAnchor(passage.passage_id)}
      tabIndex={-1}
      aria-labelledby={headingId}
      className="passage flex flex-col gap-3 py-5"
    >
      <h3 id={headingId} className="sr-only">
        {fr.passage.heading(passage.rank)}
      </h3>
      <blockquote
        lang={passage.language}
        cite={passage.source.url}
        className="quoted [overflow-wrap:anywhere]"
      >
        {before}
        {evidence !== "" && <mark title={fr.passage.evidenceLabel}>{evidence}</mark>}
        {after}
      </blockquote>
      {passage.unclassified !== null && <p>{fr.passage.unclassified[passage.unclassified]}</p>}
      {passage.flags.length > 0 && (
        <ul className="flex list-none flex-wrap gap-2" aria-label={fr.passage.flagsLabel}>
          {passage.flags.map((flag) => (
            <li key={flag} className="rounded-sm border border-control px-2 py-0.5 text-xs">
              {fr.passage.flags[flag]}
            </li>
          ))}
        </ul>
      )}
      <div className="flex items-end justify-between gap-3">
        <div className="min-w-0 [overflow-wrap:anywhere]">
          <Provenance passage={passage} />
          <MomentLine url={passage.source.url} moment={passage.moment} />
        </div>
        <button
          type="button"
          className={`${quietButton} shrink-0`}
          aria-expanded={open}
          aria-controls={moreId}
          aria-label={
            open ? fr.passage.lessLabel(passage.rank) : fr.passage.moreLabel(passage.rank)
          }
          onClick={() => setOpen(!open)}
        >
          {open ? fr.passage.less : fr.passage.more}
        </button>
      </div>
      <div id={moreId} hidden={!open}>
        <div className="flex flex-wrap items-center gap-2 rounded-sm bg-surface p-3">
          <PassageContext
            statementId={passage.statement_id}
            passageId={passage.passage_id}
            rank={passage.rank}
          />
          <Link
            href={`/parole/${passage.statement_id}#${passageAnchor(passage.passage_id)}`}
            className={quietButton}
            aria-label={fr.passage.statementLinkLabel(passage.rank)}
          >
            {fr.passage.statementLink}
          </Link>
          {passage.label !== null && <FeedbackForm queryId={queryId} passage={passage} />}
          <Link
            href={`/signaler?passage=${passage.passage_id}`}
            className={quietButton}
            aria-label={fr.passage.reportLabel(passage.rank)}
          >
            {fr.passage.report}
          </Link>
          <Details passage={passage} />
        </div>
      </div>
    </article>
  );
}
