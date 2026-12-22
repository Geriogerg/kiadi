import type { Metadata } from "next";
import { Suspense } from "react";
import { ModerationBatch } from "@/components/moderation-batch";
import { fr } from "@/i18n/fr";

// A fixed title: the words and the names a moderator reads never go into a page title. Not
// indexed (root layout).
export const metadata: Metadata = {
  title: fr.moderation.batch.title,
};

async function Batch({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <ModerationBatch batchId={id} />;
}

/** A batch of entries, as a moderator reads and decides it (roadmap S37). */
export default function ModerationBatchRoute({ params }: { params: Promise<{ id: string }> }) {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.moderation.batch.title}</h1>
      {/* The id is known at request time only: the shell is static, the batch after. */}
      <Suspense fallback={<p>{fr.moderation.batch.loading}</p>}>
        <Batch params={params} />
      </Suspense>
    </main>
  );
}
