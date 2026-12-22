import type { Metadata } from "next";
import { ModerationReports } from "@/components/moderation-reports";
import { fr } from "@/i18n/fr";

// A fixed title. Not indexed (root layout).
export const metadata: Metadata = {
  title: fr.moderation.reports.title,
};

/**
 * The open reports (roadmap S25c), priority categories first: never who sent them. Read by the
 * browser with the session cookie of a moderator: the page itself is static.
 */
export default function ModerationReportsPage() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.moderation.title}</h1>
      <ModerationReports />
    </main>
  );
}
