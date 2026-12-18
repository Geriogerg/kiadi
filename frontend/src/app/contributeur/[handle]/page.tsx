import type { Metadata } from "next";
import Link from "next/link";
import { ContributorProfileView } from "@/components/contributor-profile";
import { link } from "@/components/styles";
import { fr } from "@/i18n/fr";
import { ApiError, getContributor, type ContributorProfile } from "@/lib/paroles";
import { readFilters } from "@/lib/profile";

// The server renders the whole page before it answers: it reads without JavaScript, and its
// pages are plain links. So the page is allowed to wait for its data, with no loading state.
export const instant = false;

// A fixed title: a handle may be a name its owner would rather not see in a history or a
// bookmark. Not indexed (root layout).
export const metadata: Metadata = {
  title: fr.contributor.title,
};

type Params = Promise<{ handle: string }>;
type Query = Promise<Record<string, string | string[] | undefined>>;

const MAIN = "mx-auto flex w-full max-w-3xl flex-1 flex-col gap-8 px-6 py-10";

/** The public profile of a contributor and a page of their published statements (S24). */
export default async function ContributorPage({
  params,
  searchParams,
}: {
  params: Params;
  searchParams: Query;
}) {
  const { handle } = await params;
  // The cursor of the address, kept only if it has the shape of one (as on a person's page).
  let { cursor } = readFilters(await searchParams);
  let profile: ContributorProfile;
  let stale = false;
  try {
    try {
      profile = await getContributor(handle, cursor);
    } catch (error) {
      // A cursor of another time (an old link): the most recent statements instead.
      if (!(cursor !== null && error instanceof ApiError && error.status === 422)) throw error;
      cursor = null;
      stale = true;
      profile = await getContributor(handle);
    }
  } catch (error) {
    const status = error instanceof ApiError ? error.status : 0;
    // An unknown handle, a private profile, a robot: the same answer.
    const missing = status === 404 || status === 422;
    return (
      <main className={MAIN}>
        <h1 className="text-3xl font-semibold tracking-tight">{fr.contributor.title}</h1>
        <p role="alert">{missing ? fr.contributor.notFound : fr.contributor.error}</p>
        <p>
          <Link href="/" className={link}>
            {fr.contributor.backHome}
          </Link>
        </p>
      </main>
    );
  }
  return (
    <main className={MAIN}>
      {stale && <p role="status">{fr.contributor.staleCursor}</p>}
      <ContributorProfileView profile={profile} cursor={cursor} />
    </main>
  );
}
