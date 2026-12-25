import Link from "next/link";
import { useId } from "react";
import { fr } from "@/i18n/fr";
import { formatSpoken, sourceHost, sourceKindLabel } from "@/lib/format";
import type { TimelineItem } from "@/lib/paroles";
import { isFiltered, profileHref, type ProfileFilters } from "@/lib/profile";
import { ContributorName } from "@/components/contributor-profile";
import { MomentLine } from "@/components/recording-moment";
import { link, muted, quietButton } from "@/components/styles";

const EXTERNAL = "noopener noreferrer external";

/** Consecutive statements of the same year (the API sends them newest first, undated last). */
function byYear(items: TimelineItem[]): { year: string | null; items: TimelineItem[] }[] {
  const groups: { year: string | null; items: TimelineItem[] }[] = [];
  for (const item of items) {
    const year = item.spoken_date === null ? null : item.spoken_date.slice(0, 4);
    const last = groups.at(-1);
    if (last !== undefined && last.year === year) last.items.push(item);
    else groups.push({ year, items: [item] });
  }
  return groups;
}

function SourceLine({ item }: { item: TimelineItem }) {
  const { source } = item;
  const host = sourceHost(source.url);
  const name = source.title ?? sourceKindLabel(source);
  const origin = source.publisher ?? host;
  return (
    <>
      <p className={muted}>
        <a href={source.url} rel={EXTERNAL} className={link}>
          {name}
          {origin !== null && `${fr.separator}${origin}`}
        </a>
      </p>
      <MomentLine url={source.url} moment={item.moment} />
    </>
  );
}

function Entry({ item }: { item: TimelineItem }) {
  const { excerpt } = item;
  return (
    <article className="flex min-w-0 flex-col gap-2 border-b border-border pb-5">
      <p className="text-sm font-medium">
        {item.spoken_date === null ? (
          fr.passage.dateUnknown
        ) : (
          <time dateTime={item.spoken_date}>{formatSpoken(item.spoken_date)}</time>
        )}
      </p>
      {/* Only the person's own words inside the paragraph; the marks of a cut stay outside. */}
      <blockquote cite={item.source.url} className="[overflow-wrap:anywhere]">
        {excerpt.cut_before && <span className="text-muted">{fr.profile.timeline.cut} </span>}
        <p className="inline">{excerpt.text}</p>
        {excerpt.cut_after && <span className="text-muted"> {fr.profile.timeline.cut}</span>}
      </blockquote>
      <SourceLine item={item} />
      <p className={muted}>
        <span>{fr.passage.verification[item.verification_level]}</span>
        {item.layer === "community" && (
          <>
            {fr.separator}
            <ContributorName handle={item.contributor} profile={item.contributor_profile} />
          </>
        )}
      </p>
      {item.topics.length > 0 && (
        <ul className="flex list-none flex-wrap gap-2 text-sm">
          {item.topics.map((topic) => (
            <li key={topic.slug} className="rounded-sm border border-border px-2 py-0.5">
              {topic.label}
            </li>
          ))}
        </ul>
      )}
      <p>
        <Link href={`/parole/${encodeURIComponent(item.statement_id)}`} className={link}>
          {fr.profile.timeline.read}
        </Link>
      </p>
    </article>
  );
}

/**
 * One page of the statements of a person, grouped by year: each with its date as the source
 * stated it, an excerpt of the person's own words, its source and its themes. The next page is
 * a link that keeps the filters.
 */
export function Timeline({
  personId,
  items,
  nextCursor,
  filters,
}: {
  personId: string;
  items: TimelineItem[];
  nextCursor: string | null;
  filters: ProfileFilters;
}) {
  const titleId = useId();
  return (
    <section aria-labelledby={titleId} className="flex min-w-0 flex-col gap-6">
      <h2 id={titleId} className="text-xl font-semibold">
        {fr.profile.timeline.title}
      </h2>
      {items.length === 0 && (
        <p>{isFiltered(filters) ? fr.profile.timeline.emptyFiltered : fr.profile.timeline.empty}</p>
      )}
      {byYear(items).map((group) => (
        <section key={group.year ?? "undated"} className="flex flex-col gap-5">
          <h3 className="border-b-3 border-accent pb-1 text-2xl font-semibold">
            {group.year ?? fr.profile.timeline.undated}
          </h3>
          {group.items.map((item) => (
            <Entry key={item.statement_id} item={item} />
          ))}
        </section>
      ))}
      {(nextCursor !== null || filters.cursor !== null) && (
        <nav aria-label={fr.profile.timeline.title} className="flex flex-wrap gap-3">
          {filters.cursor !== null && (
            <Link
              href={profileHref(personId, { ...filters, cursor: null })}
              className={quietButton}
            >
              {fr.profile.timeline.first}
            </Link>
          )}
          {nextCursor !== null && (
            <Link
              href={profileHref(personId, { ...filters, cursor: nextCursor })}
              rel="next"
              className={quietButton}
            >
              {fr.profile.timeline.next}
            </Link>
          )}
        </nav>
      )}
    </section>
  );
}
