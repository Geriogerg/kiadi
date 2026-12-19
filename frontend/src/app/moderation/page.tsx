import type { Metadata } from "next";
import { ModerationQueue } from "@/components/moderation-queue";
import { fr } from "@/i18n/fr";

// A fixed title. Not indexed (root layout).
export const metadata: Metadata = {
  title: fr.moderation.title,
};

/**
 * The moderation queue (roadmap S25): the contributions the checks held for a person. Read by
 * the browser with the session cookie of a moderator: the page itself is static.
 */
export default function ModerationPage() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.moderation.title}</h1>
      <h2 className="text-xl font-semibold">{fr.moderation.queue.title}</h2>
      <ModerationQueue />
    </main>
  );
}
