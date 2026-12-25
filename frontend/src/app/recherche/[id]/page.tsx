import type { Metadata } from "next";
import { Suspense } from "react";
import { ClaimResult } from "@/components/claim-result";
import { fr } from "@/i18n/fr";

// A fixed title, on purpose: the hypothesis of a search never goes into a page title (history,
// bookmarks, previews of a shared link). The page is not indexed (root layout).
export const metadata: Metadata = {
  title: fr.result.title,
};

async function Result({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <ClaimResult queryId={id} />;
}

/** The result of a search, at its opaque id: the link to share. */
export default function ResultPage({ params }: { params: Promise<{ id: string }> }) {
  return (
    <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-6 px-4 py-10 sm:px-6">
      {/* The id is known at request time only: the shell is static, the result comes after. */}
      <Suspense fallback={<p role="status">{fr.result.loading}</p>}>
        <Result params={params} />
      </Suspense>
    </main>
  );
}
