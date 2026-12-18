import type { Metadata } from "next";
import { MyContributions } from "@/components/my-contributions";
import { fr } from "@/i18n/fr";

// A fixed title. Not indexed (root layout).
export const metadata: Metadata = {
  title: fr.contribution.mine.title,
};

/**
 * "Mes contributions" (roadmap S24): the account's proposals and where each one is. Read by
 * the browser with the session cookie: the page itself is static.
 */
export default function MyContributionsPage() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.contribution.mine.title}</h1>
      <MyContributions />
    </main>
  );
}
