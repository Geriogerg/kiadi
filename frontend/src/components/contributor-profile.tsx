import Link from "next/link";
import { useId } from "react";
import { fr } from "@/i18n/fr";
import { formatSpoken, sourceHost, sourceKindLabel } from "@/lib/format";
import type { ContributedStatement, ContributorProfile } from "@/lib/paroles";
import { MomentLine } from "@/components/recording-moment";
import { link, muted, panel, quietButton } from "@/components/styles";

const { contributor: texts } = fr;
const EXTERNAL = "noopener noreferrer external";

/** The address of a page of a profile; the first page has no cursor. */
export function contributorHref(handle: string, cursor: string | null = null): string {
  const path = `/contributeur/${encodeURIComponent(handle)}`;
  return cursor === null ? path : `${path}?${new URLSearchParams({ curseur: cursor })}`;
}

function Statement({ item }: { item: ContributedStatement }) {
  const { excerpt, source } = item;
  const origin = source.publisher ?? sourceHost(source.url);
  return (
    <article className={`${panel} flex flex-col gap-2`}>
      <p className="text-sm font-medium">
        <Link href={`/personne/${item.person.id}`} className={link}>
          {item.person.name}
        </Link>
        {fr.separator}
        {item.spoken_date === null ? (
          fr.passage.dateUnknown
        ) : (
          <time dateTime={item.spoken_date}>{formatSpoken(item.spoken_date)}</time>
        )}
      </p>
      {/* Only the person's own words inside the paragraph; the marks of a cut stay outside. */}
      <blockquote
        cite={source.url}
        className="border-l-4 border-border pl-3 [overflow-wrap:anywhere]"
      >
        {excerpt.cut_before && <span className="text-muted">{fr.profile.timeline.cut} </span>}
        <p className="inline">{excerpt.text}</p>
        {excerpt.cut_after && <span className="text-muted"> {fr.profile.timeline.cut}</span>}
      </blockquote>
      <p className={muted}>
        <a href={source.url} rel={EXTERNAL} className={link}>
          {source.title ?? sourceKindLabel(source)}
          {origin !== null && `${fr.separator}${origin}`}
        </a>
      </p>
      <MomentLine url={source.url} moment={item.moment} />
      <p className={muted}>
        {fr.passage.verification[item.verification_level]}
        {fr.separator}
        <Link href={`/parole/${item.statement_id}`} className={link}>
          {texts.open}
        </Link>
      </p>
    </article>
  );
}

/**
 * A contributor as everyone may see them (roadmap S24, ADR-0035): their handle, the month they
 * signed up (none once the account is deleted), how many of their statements are published or
 * were moderated, and a page of the published ones. Nothing that waits or was refused.
 */
export function ContributorProfileView({
  profile,
  cursor,
}: {
  profile: ContributorProfile;
  cursor: string | null;
}) {
  const id = useId();
  return (
    <>
      <header className="flex flex-col gap-2">
        <h1 className="text-3xl font-semibold tracking-tight [overflow-wrap:anywhere]">
          {texts.handle(profile.handle)}
        </h1>
        {profile.deleted ? (
          <p>{texts.deleted}</p>
        ) : (
          profile.since !== null && <p>{texts.since(formatSpoken(profile.since))}</p>
        )}
        <ul aria-label={texts.counts} className="flex list-none flex-wrap gap-x-6 gap-y-1">
          <li>{texts.published(profile.published)}</li>
          <li>{texts.moderated(profile.moderated)}</li>
        </ul>
      </header>
      <section aria-labelledby={`${id}-statements`} className="flex flex-col gap-4">
        <h2 id={`${id}-statements`} className="text-xl font-semibold">
          {texts.statements}
        </h2>
        {profile.statements.length === 0 ? (
          <p>{texts.none}</p>
        ) : (
          profile.statements.map((item) => <Statement key={item.statement_id} item={item} />)
        )}
        {(profile.next_cursor !== null || cursor !== null) && (
          <p className="flex flex-wrap gap-4">
            {cursor !== null && (
              <Link href={contributorHref(profile.handle)} className={quietButton}>
                {texts.first}
              </Link>
            )}
            {profile.next_cursor !== null && (
              <Link
                href={contributorHref(profile.handle, profile.next_cursor)}
                rel="next"
                className={quietButton}
              >
                {texts.next}
              </Link>
            )}
          </p>
        )}
      </section>
    </>
  );
}

/**
 * Who brought a statement of the community: their handle, linked to their public profile when
 * the site shows one (`profile`; a hidden one is not, S25); a statement without one (none to
 * show) names the community.
 */
export function ContributorName({ handle, profile }: { handle: string | null; profile: boolean }) {
  if (handle === null || !profile) return <span>{fr.passage.community(handle)}</span>;
  return (
    <Link href={contributorHref(handle)} className={link}>
      {fr.passage.community(handle)}
    </Link>
  );
}
