import type { Metadata } from "next";
import { Suspense } from "react";
import { ModerationItem } from "@/components/moderation-item";
import { fr } from "@/i18n/fr";

// A fixed title: the words and the names a moderator reads never go into a page title. Not
// indexed (root layout).
export const metadata: Metadata = {
  title: fr.moderation.item.title,
};

async function Item({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <ModerationItem contributionId={id} />;
}

/** A held contribution, as a moderator reads and decides it (roadmap S25). */
export default function ModerationItemRoute({ params }: { params: Promise<{ id: string }> }) {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.moderation.item.title}</h1>
      {/* The id is known at request time only: the shell is static, the contribution after. */}
      <Suspense fallback={<p>{fr.moderation.item.loading}</p>}>
        <Item params={params} />
      </Suspense>
    </main>
  );
}
