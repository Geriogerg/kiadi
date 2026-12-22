import type { Metadata } from "next";
import { Suspense } from "react";
import { ModerationReport } from "@/components/moderation-report";
import { fr } from "@/i18n/fr";

// A fixed title: the words a moderator reads, and who sent them, never go into a page title.
// Not indexed (root layout).
export const metadata: Metadata = {
  title: fr.moderation.report.title,
};

async function Report({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  // A new page for another report: nothing read of the one before stays on screen.
  return <ModerationReport key={id} reportId={id} />;
}

/** One report, as a moderator reads and decides it (roadmap S25c). */
export default function ModerationReportRoute({ params }: { params: Promise<{ id: string }> }) {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.moderation.report.title}</h1>
      {/* The id is known at request time only: the shell is static, the report after. */}
      <Suspense fallback={<p>{fr.moderation.report.loading}</p>}>
        <Report params={params} />
      </Suspense>
    </main>
  );
}
