import type { Metadata } from "next";
import { PersonProposalForm } from "@/components/person-proposal-form";
import { fr } from "@/i18n/fr";
import { termsVersion } from "@/lib/terms";

// A fixed title: nothing typed goes into it. Not indexed (root layout).
export const metadata: Metadata = {
  title: fr.contribution.personForm.title,
};

/**
 * "Proposer une personne" (roadmap S24): a public figure the site does not show yet, for a
 * moderator to decide. The version of the CGU is the one this build shows.
 */
export default function PersonProposalPage() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.contribution.personForm.title}</h1>
      <p>{fr.contribution.personForm.intro}</p>
      <PersonProposalForm termsVersion={termsVersion()} />
    </main>
  );
}
