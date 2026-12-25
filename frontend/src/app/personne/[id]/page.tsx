import type { Metadata } from "next";
import Link from "next/link";
import { cache } from "react";
import { PersonHeader } from "@/components/person-header";
import { link, quietButton } from "@/components/styles";
import { Timeline } from "@/components/timeline";
import { TimelineFilters } from "@/components/timeline-filters";
import { TopicList } from "@/components/topic-list";
import { fr } from "@/i18n/fr";
import {
  ApiError,
  getPerson,
  getPersonTimeline,
  getPersonTopics,
  type PersonDetail,
  type PersonTopic,
  type Timeline as TimelinePage,
} from "@/lib/paroles";
import { profileHref, readFilters, type ProfileFilters } from "@/lib/profile";

// The server renders the whole page before it answers (roadmap S14): it reads without
// JavaScript, and its filters are plain links and a plain form. So the page is allowed to
// wait for its data, with no loading state.
export const instant = false;

type Params = Promise<{ id: string }>;
type Query = Promise<Record<string, string | string[] | undefined>>;
type Loaded = { kind: "found"; person: PersonDetail } | { kind: "missing" } | { kind: "error" };

// Asked once per request, by the title and by the page.
const loadPerson = cache(async (id: string): Promise<Loaded> => {
  try {
    return { kind: "found", person: await getPerson(id) };
  } catch (error) {
    const status = error instanceof ApiError ? error.status : 0;
    // An id that is not one, a person unknown or not accepted: the same answer.
    return { kind: status === 404 || status === 422 ? "missing" : "error" };
  }
});

// The name of a public person may be in a title; their words never are. Not indexed (root
// layout).
export async function generateMetadata({ params }: { params: Params }): Promise<Metadata> {
  const loaded = await loadPerson((await params).id);
  return {
    title:
      loaded.kind === "found"
        ? fr.profile.title(loaded.person.display_name)
        : fr.profile.fallbackTitle,
  };
}

const MAIN = "mx-auto flex w-full max-w-5xl flex-1 flex-col gap-10 px-4 py-10 sm:px-6";

function Unavailable({ missing }: { missing: boolean }) {
  // Written in the page itself: the "not found" page of the framework needs JavaScript.
  return (
    <main className={MAIN}>
      <h1 className="text-3xl font-semibold tracking-tight">{fr.profile.fallbackTitle}</h1>
      <p role="alert">{missing ? fr.profile.notFound : fr.profile.error}</p>
      <p>
        <Link href="/" className={link}>
          {fr.profile.backToSearch}
        </Link>
      </p>
    </main>
  );
}

/** The profile of a person: who they are, the themes they talked about, their statements. */
export default async function ProfilePage({
  params,
  searchParams,
}: {
  params: Params;
  searchParams: Query;
}) {
  const { id } = await params;
  const loaded = await loadPerson(id);
  if (loaded.kind !== "found") return <Unavailable missing={loaded.kind === "missing"} />;
  const { person } = loaded;

  let topics: PersonTopic[];
  try {
    topics = await getPersonTopics(person.id);
  } catch {
    return <Unavailable missing={false} />;
  }
  const asked = readFilters(await searchParams);
  // A theme the person never talked about filters nothing: it is dropped like any bad value.
  const filters: ProfileFilters = {
    ...asked,
    theme: topics.some((topic) => topic.slug === asked.theme) ? asked.theme : null,
  };
  let page: TimelinePage | null;
  try {
    page = await getPersonTimeline(person.id, {
      topic: filters.theme,
      from: filters.from,
      to: filters.to,
      cursor: filters.cursor,
    });
  } catch {
    page = null; // a cursor of another time, or the API went away: the rest stays readable
  }

  return (
    <main className={MAIN}>
      <PersonHeader person={person} />
      {/* What narrows the timeline: beside it on a wide screen, before it on a narrow one. */}
      <div className="grid grid-cols-1 gap-x-12 gap-y-8 lg:grid-cols-[18rem_minmax(0,1fr)]">
        <div className="flex min-w-0 flex-col gap-8">
          <TopicList personId={person.id} topics={topics} filters={filters} />
          <TimelineFilters personId={person.id} filters={filters} />
        </div>
        {page === null ? (
          <div className="flex flex-col gap-3">
            <p role="alert">{fr.profile.timeline.error}</p>
            <p>
              <Link href={profileHref(person.id)} className={quietButton}>
                {fr.profile.timeline.first}
              </Link>
            </p>
          </div>
        ) : (
          <Timeline
            personId={person.id}
            items={page.items}
            nextCursor={page.next_cursor}
            filters={filters}
          />
        )}
      </div>
    </main>
  );
}
