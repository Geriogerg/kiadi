import type { Metadata } from "next";
import { Suspense } from "react";
import { ContributionPanel } from "@/components/contribution-panel";
import { fr } from "@/i18n/fr";

// A fixed title: the words proposed never go into a page title. Not indexed (root layout).
export const metadata: Metadata = {
  title: fr.contribution.panel.title,
};

async function Contribution({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <ContributionPanel contributionId={id} />;
}

/** One contribution of the account, its checks followed live (roadmap S24). */
export default function ContributionRoute({ params }: { params: Promise<{ id: string }> }) {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.contribution.panel.title}</h1>
      {/* The id is known at request time only: the shell is static, the contribution after. */}
      <Suspense fallback={<p>{fr.contribution.panel.loading}</p>}>
        <Contribution params={params} />
      </Suspense>
    </main>
  );
}
