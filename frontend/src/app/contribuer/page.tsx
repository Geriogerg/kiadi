import type { Metadata } from "next";
import Link from "next/link";
import { ContributionWizard } from "@/components/contribution-wizard";
import { link } from "@/components/styles";
import { fr } from "@/i18n/fr";
import { termsVersion } from "@/lib/terms";

// A fixed title: nothing typed goes into it. Not indexed (root layout).
export const metadata: Metadata = {
  title: fr.contribution.wizard.title,
};

/**
 * "Contribuer" (roadmap S24): a statement proposed in three steps. The version of the CGU is
 * read from the document this build shows: an account on an older one accepts it here.
 */
export default function ContributePage() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.contribution.wizard.title}</h1>
      <p>{fr.contribution.wizard.intro}</p>
      <p>
        <Link href="/contribuer/regles" className={link}>
          {fr.contribution.wizard.rules}
        </Link>
      </p>
      <ContributionWizard termsVersion={termsVersion()} />
    </main>
  );
}
