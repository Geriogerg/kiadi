import Link from "next/link";
import { useId } from "react";
import { fr } from "@/i18n/fr";
import type { PersonTopic } from "@/lib/paroles";
import { profileHref, type ProfileFilters } from "@/lib/profile";
import { link, muted } from "@/components/styles";

/**
 * The themes a person talked about, the most present first. Each one is a link that narrows the
 * timeline to it (from its first page, the period kept); the chosen one is marked and defined.
 */
export function TopicList({
  personId,
  topics,
  filters,
}: {
  personId: string;
  topics: PersonTopic[];
  filters: ProfileFilters;
}) {
  const titleId = useId();
  const chosen = topics.find((topic) => topic.slug === filters.theme) ?? null;
  const href = (theme: string | null) => profileHref(personId, { ...filters, theme, cursor: null });
  return (
    <section aria-labelledby={titleId} className="flex flex-col gap-3">
      <h2 id={titleId} className="text-xl font-semibold">
        {fr.profile.topics.title}
      </h2>
      {topics.length === 0 ? (
        <p className={muted}>{fr.profile.topics.none}</p>
      ) : (
        <>
          <ul className="flex list-none flex-wrap gap-2">
            {topics.map((topic) => (
              <li key={topic.slug}>
                <Link
                  href={href(topic.slug)}
                  aria-current={topic.slug === filters.theme ? "true" : undefined}
                  className="inline-block rounded-md border border-control px-3 py-1.5 text-sm hover:bg-surface aria-[current=true]:bg-foreground aria-[current=true]:text-background"
                >
                  <span className="font-medium">{topic.label}</span>{" "}
                  <span>{fr.profile.topics.count(topic.passages)}</span>
                </Link>
              </li>
            ))}
          </ul>
          {chosen !== null && (
            <p>
              {chosen.definition !== null && (
                <span>{fr.profile.topics.definition(chosen.label, chosen.definition)} </span>
              )}
              <Link href={href(null)} className={link}>
                {fr.profile.topics.all}
              </Link>
            </p>
          )}
          <p className={muted}>
            <span>{fr.profile.topics.automatic}</span>{" "}
            <Link href="/methodologie#themes" className={link}>
              {fr.profile.topics.method}
            </Link>
          </p>
        </>
      )}
    </section>
  );
}
