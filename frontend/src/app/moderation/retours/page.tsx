import type { Metadata } from "next";
import { ModerationFeedback } from "@/components/moderation-feedback";
import { fr } from "@/i18n/fr";

// A fixed title. Not indexed (root layout).
export const metadata: Metadata = {
  title: fr.moderation.feedback.title,
};

/**
 * Readers' feedback on stance labels (roadmap S25c), each reviewed once; the kept ones on
 * demand. Read by the browser with the session cookie of a moderator: the page itself is static.
 */
export default function ModerationFeedbackPage() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.moderation.title}</h1>
      <ModerationFeedback />
    </main>
  );
}
