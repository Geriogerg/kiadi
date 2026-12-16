import type { Metadata } from "next";
import { LinkLanding } from "@/components/link-landing";
import { fr } from "@/i18n/fr";

// A fixed title: the token is in the address, never in the title. Not indexed (root layout).
export const metadata: Metadata = {
  title: fr.account.link.title,
};

/**
 * The page a mailed link opens (roadmap S19, ADR-0032). The token is after the "#", read by
 * the browser only: the page itself is static.
 */
export default function LinkPage() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.account.link.title}</h1>
      <LinkLanding />
    </main>
  );
}
