import type { Metadata } from "next";
import { Suspense } from "react";
import { ModerationStatementAppeal } from "@/components/moderation-appeal";
import { fr } from "@/i18n/fr";

// A fixed title: the words a moderator reads never go into a page title. Not indexed (root
// layout).
export const metadata: Metadata = {
  title: fr.moderation.statementAppeal.title,
};

async function Appeal({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <ModerationStatementAppeal appealId={id} />;
}

/** The appeal of a hidden statement, as a moderator reads and answers it (roadmap S25c). */
export default function ModerationAppealRoute({ params }: { params: Promise<{ id: string }> }) {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">
        {fr.moderation.statementAppeal.title}
      </h1>
      {/* The id is known at request time only: the shell is static, the appeal after. */}
      <Suspense fallback={<p>{fr.moderation.statementAppeal.loading}</p>}>
        <Appeal params={params} />
      </Suspense>
    </main>
  );
}
