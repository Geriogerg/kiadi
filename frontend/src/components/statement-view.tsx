import Link from "next/link";
import { useId, type ReactNode } from "react";
import { fr } from "@/i18n/fr";
import { formatDay, formatSpoken, isTweet, sourceKindLabel } from "@/lib/format";
import type { Statement } from "@/lib/paroles";
import { contributorHref } from "@/components/contributor-profile";
import { Turns } from "@/components/passage-context";
import { RecordingMoment } from "@/components/recording-moment";
import { link, muted, panel, quietButton } from "@/components/styles";
import { passageAnchor } from "@/components/summary-block";

const EXTERNAL = "noopener noreferrer external";

function Section({ title, children }: { title: string; children: ReactNode }) {
  const titleId = useId();
  return (
    <section aria-labelledby={titleId} className="flex flex-col gap-2">
      <h2 id={titleId} className="text-xl font-semibold">
        {title}
      </h2>
      {children}
    </section>
  );
}

function Words({ statement, target }: { statement: Statement; target: string | null }) {
  const passages = [...statement.passages].sort((a, b) => a.ordinal - b.ordinal);
  return (
    <blockquote
      lang={statement.language}
      cite={statement.source.url}
      className="border-l-2 border-accent pl-4 text-xl leading-relaxed [overflow-wrap:anywhere]"
    >
      {passages.length === 0
        ? statement.text
        : passages.map((passage, index) => (
            <span key={passage.id}>
              {index > 0 && " "}
              {/* The anchor of a passage: what a search result links to. */}
              <span
                id={passageAnchor(passage.id)}
                className="passage-part"
                aria-current={passage.id === target ? "true" : undefined}
              >
                {passage.text}
              </span>
            </span>
          ))}
    </blockquote>
  );
}

function Context({ statement }: { statement: Statement }) {
  const turns = (items: Statement["context"]["before"]) =>
    items.map((item) => ({ speaker: item.person.display_name, text: item.text }));
  const { before, after } = statement.context;
  return (
    <Section title={fr.statement.contextTitle}>
      <Turns label={fr.context.before} turns={turns(before)} />
      <Turns label={fr.context.after} turns={turns(after)} />
      {before.length + after.length === 0 && <p className={muted}>{fr.context.none}</p>}
    </Section>
  );
}

function SourceBlock({ statement }: { statement: Statement }) {
  const source = statement.source;
  const { moment } = statement;
  const facts: [string, ReactNode][] = [
    [fr.statement.source.kind, sourceKindLabel(source)],
    [
      fr.recording.moment,
      moment === null ? null : (
        <RecordingMoment url={source.url} startMs={moment.start_ms} endMs={moment.end_ms} />
      ),
    ],
    [fr.statement.source.publisher, source.publisher],
    [fr.statement.source.title, source.title],
    [
      fr.statement.source.published,
      source.published_date === null ? null : formatSpoken(source.published_date),
    ],
    [fr.statement.source.license, source.license],
    [fr.statement.source.record, statement.source_record_id],
  ];
  return (
    <Section title={fr.statement.sourceTitle}>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        {facts.map(
          ([name, value]) =>
            value !== null && (
              <div key={name} className="contents">
                <dt className="text-muted">{name}</dt>
                <dd className="[overflow-wrap:anywhere]">{value}</dd>
              </div>
            ),
        )}
      </dl>
      <p>
        <a href={source.url} rel={EXTERNAL} className={link}>
          {isTweet(source) ? fr.statement.tweetLink : fr.statement.sourceLink}
        </a>
      </p>
    </Section>
  );
}

function Archives({ statement }: { statement: Statement }) {
  // Only a copy the public can open: a Wayback Machine capture that succeeded.
  const copies = statement.archives.filter((item) => item.url !== null && item.status === "ok");
  return (
    <Section title={fr.statement.archivesTitle}>
      {copies.length === 0 ? (
        <p className={muted}>{fr.statement.noArchive}</p>
      ) : (
        <ul className="flex list-none flex-col gap-1">
          {copies.map((copy) => (
            <li key={copy.url}>
              <a href={copy.url ?? undefined} rel={EXTERNAL} className={link}>
                {fr.statement.archive(
                  copy.captured_at === null ? null : formatDay(copy.captured_at),
                )}
              </a>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

function Verification({ statement }: { statement: Statement }) {
  const { contributor, contributor_kind: kind, contributor_profile: profile } = statement;
  return (
    <Section title={fr.statement.verificationTitle}>
      <p>
        <strong className="font-medium">
          {fr.passage.verification[statement.verification_level]}
        </strong>
        {fr.colon}
        {fr.statement.verificationHelp[statement.verification_level]}
      </p>
      <p className={muted}>
        {fr.statement.layer[statement.layer]}
        {contributor !== null && kind === "bot" && ` ${fr.statement.contributor.bot(contributor)}`}
        {contributor !== null && kind === "human" && (
          <>
            {" "}
            {fr.statement.contributor.humanBefore}
            {profile ? (
              <Link href={contributorHref(contributor)} className={link}>
                {fr.contributor.handle(contributor)}
              </Link>
            ) : (
              fr.contributor.handle(contributor)
            )}
            {fr.statement.contributor.humanAfter}
          </>
        )}
      </p>
    </Section>
  );
}

/**
 * The replies published for this statement (right of reply), oldest first. A reply is the text
 * of who asked for it, not words found in the source: it is never marked up as a quotation.
 */
function Replies({ statement }: { statement: Statement }) {
  if (statement.replies.length === 0) return null;
  return (
    <Section title={fr.statement.repliesTitle}>
      <p className={muted}>{fr.statement.repliesNote}</p>
      <ul className="flex list-none flex-col gap-4">
        {statement.replies.map((reply, index) => (
          <li key={`${reply.published_at}-${index}`} className={`${panel} flex flex-col gap-2`}>
            <p className="whitespace-pre-line [overflow-wrap:anywhere]">{reply.text}</p>
            <p className={muted}>
              {fr.statement.replyBy[reply.capacity]}
              {fr.statement.replyPublished}
              <time dateTime={reply.published_at}>{formatDay(reply.published_at)}</time>
            </p>
          </li>
        ))}
      </ul>
    </Section>
  );
}

/**
 * Everything about one statement: the person's own words in their language, what surrounds
 * them, where they come from, the archived copies of the source and how far they were verified
 * (roadmap S13), then the replies published for it (S15). `target` is the passage a link points
 * to; `children` (the history) come before the requests a reader can make. A wide screen puts
 * the source and its verification beside the words (S36); a narrow one, after their context.
 */
export function StatementView({
  statement,
  target,
  children,
}: {
  statement: Statement;
  target: string | null;
  children?: ReactNode;
}) {
  return (
    <article className="flex flex-col gap-8">
      <header className="flex flex-col gap-1">
        <h1 className="text-3xl font-medium tracking-tight sm:text-4xl">
          {fr.statement.headingBefore}
          <Link href={`/personne/${encodeURIComponent(statement.person.id)}`} className={link}>
            {statement.person.display_name}
          </Link>
        </h1>
        <p className={muted}>
          {fr.statement.date}
          {fr.colon}
          {statement.spoken_date === null ? (
            fr.passage.dateUnknown
          ) : (
            <time dateTime={statement.spoken_date}>{formatSpoken(statement.spoken_date)}</time>
          )}
        </p>
      </header>
      {/* The second row takes the height the source column has left over. */}
      <div className="grid grid-cols-1 gap-x-12 gap-y-8 lg:grid-cols-[minmax(0,1fr)_20rem] lg:grid-rows-[auto_1fr]">
        <div className="flex min-w-0 flex-col gap-8">
          <Section title={fr.statement.textTitle}>
            <Words statement={statement} target={target} />
          </Section>
          <Context statement={statement} />
        </div>
        <div
          className={`${panel} flex min-w-0 flex-col gap-6 self-start lg:col-start-2 lg:row-span-2 lg:row-start-1`}
        >
          <SourceBlock statement={statement} />
          <Archives statement={statement} />
          <Verification statement={statement} />
        </div>
        <div className="flex min-w-0 flex-col gap-8 lg:col-start-1">
          <Replies statement={statement} />
          {children}
          <nav aria-label={fr.statement.actionsLabel} className="flex flex-wrap gap-2">
            <Link href={`/droit-de-reponse?parole=${statement.id}`} className={quietButton}>
              {fr.statement.reply}
            </Link>
            <Link href={`/signaler?parole=${statement.id}`} className={quietButton}>
              {fr.statement.report}
            </Link>
          </nav>
        </div>
      </div>
    </article>
  );
}
