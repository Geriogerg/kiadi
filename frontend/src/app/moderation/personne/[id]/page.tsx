import type { Metadata } from "next";
import { Suspense } from "react";
import { ModerationPerson } from "@/components/moderation-person";
import { fr } from "@/i18n/fr";

// A fixed title: the names a moderator reads never go into a page title. Not indexed (root
// layout).
export const metadata: Metadata = {
  title: fr.moderation.person.title,
};

async function Person({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <ModerationPerson contributionId={id} />;
}

/** A proposed person, as a moderator reads and decides them (roadmap S25). */
export default function ModerationPersonRoute({ params }: { params: Promise<{ id: string }> }) {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.moderation.person.title}</h1>
      {/* The id is known at request time only: the shell is static, the proposal after. */}
      <Suspense fallback={<p>{fr.moderation.person.loading}</p>}>
        <Person params={params} />
      </Suspense>
    </main>
  );
}
