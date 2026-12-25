import type { Metadata } from "next";
import { Suspense } from "react";
import { ModerationImport } from "@/components/moderation-import";
import { fr } from "@/i18n/fr";

// A fixed title: the words and the names a moderator reads never go into a page title. Not
// indexed (root layout).
export const metadata: Metadata = {
  title: fr.moderation.import.title,
};

async function Entry({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <ModerationImport contributionId={id} />;
}

/** An entry an import held, as a moderator reads and decides it (roadmap S35b). */
export default function ModerationImportRoute({ params }: { params: Promise<{ id: string }> }) {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.moderation.import.title}</h1>
      {/* The id is known at request time only: the shell is static, the entry after. */}
      <Suspense fallback={<p>{fr.moderation.import.loading}</p>}>
        <Entry params={params} />
      </Suspense>
    </main>
  );
}
