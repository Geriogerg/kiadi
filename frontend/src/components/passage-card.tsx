import Link from "next/link";
import { useId } from "react";
import { fr } from "@/i18n/fr";
import { cutEvidence } from "@/lib/evidence";
import { formatPercent, formatSpoken, isTweet, sourceHost, sourceKindLabel } from "@/lib/format";
import type { ClaimPassage } from "@/lib/paroles";
import { ContributorName } from "@/components/contributor-profile";
import { FeedbackForm } from "@/components/feedback-form";
import { PassageContext } from "@/components/passage-context";
import { RecordingMoment } from "@/components/recording-moment";
import { link, muted, quietButton } from "@/components/styles";
import { passageAnchor } from "@/components/summary-block";

const badge = "rounded-full border border-border px-2 py-0.5 text-xs";

/**
 * Where the passage comes from: its title, else its publisher or its site; a tweet is named as
 * one, beside its publisher (X), and links to the tweet. Words heard in a recording add their
 * moment, and a link that opens the recording there (S22).
 */
function Source({ passage }: { passage: ClaimPassage }) {
  const source = passage.source;
  const kind = sourceKindLabel(source);
  const other = source.publisher ?? sourceHost(source.url) ?? source.url;
  const name = source.title ?? (isTweet(source) ? kind : other);
  const details = [
    name === kind ? null : kind,
    name === source.publisher ? null : source.publisher,
    source.license !== null ? fr.passage.sourceLicense(source.license) : null,
  ].filter((item) => item !== null);
  const { moment } = passage;
  return (
    <>
      <p className={muted}>
        {fr.passage.source}
        {fr.colon}
        <a href={source.url} rel="noopener noreferrer external" className={link}>
          {name}
        </a>
        {details.map((detail) => (
          <span key={detail}>
            {fr.separator}
            {detail}
          </span>
        ))}
      </p>
      {moment !== null && (
        <p className={muted}>
          {fr.recording.moment}
          {fr.colon}
          <RecordingMoment url={source.url} startMs={moment.start_ms} endMs={moment.end_ms} />
        </p>
      )}
    </>
  );
}

/**
 * One passage of a search: the person's own words, in their language, with the evidence of the
 * label highlighted, where they come from and how far they were verified (ADR-0009, ADR-0010).
 */
export function PassageCard({ passage, queryId }: { passage: ClaimPassage; queryId: string }) {
  const headingId = useId();
  const { before, evidence, after } = cutEvidence(passage.text, passage.evidence);
  return (
    <article
      id={passageAnchor(passage.passage_id)}
      tabIndex={-1}
      aria-labelledby={headingId}
      className="passage flex flex-col gap-3 rounded-lg border border-border p-4"
    >
      <header className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h3 id={headingId} className="font-semibold">
          {fr.passage.heading(passage.rank)}
        </h3>
        <p className={muted}>
          {passage.spoken === null ? (
            fr.passage.dateUnknown
          ) : (
            <time dateTime={passage.spoken}>{formatSpoken(passage.spoken)}</time>
          )}
        </p>
      </header>
      <blockquote
        lang={passage.language}
        cite={passage.source.url}
        className="border-l-4 border-border pl-3 [overflow-wrap:anywhere]"
      >
        {before}
        {evidence !== "" && <mark title={fr.passage.evidenceLabel}>{evidence}</mark>}
        {after}
      </blockquote>
      {passage.unclassified !== null && <p>{fr.passage.unclassified[passage.unclassified]}</p>}
      <ul className="flex list-none flex-wrap gap-2" aria-label={fr.passage.verificationLabel}>
        <li className={badge}>{fr.passage.verification[passage.verification_level]}</li>
        {passage.layer === "community" && (
          <li className={badge}>
            <ContributorName handle={passage.contributor} profile={passage.contributor_profile} />
          </li>
        )}
        {passage.confidence !== null && (
          <li className={badge}>
            {fr.passage.confidence(formatPercent(passage.confidence, { ratio: true }))}
          </li>
        )}
        {passage.flags.map((flag) => (
          <li key={flag} className={badge}>
            {fr.passage.flags[flag]}
          </li>
        ))}
      </ul>
      <Source passage={passage} />
      <div className="flex flex-wrap items-center gap-2">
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
      </div>
    </article>
  );
}
