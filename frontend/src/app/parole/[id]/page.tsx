import type { Metadata } from "next";
import { Suspense } from "react";
import { StatementPage } from "@/components/statement-page";
import { fr } from "@/i18n/fr";

// A fixed title: the words of a person never go into a page title. Not indexed (root layout).
export const metadata: Metadata = {
  title: fr.statement.title,
};

async function Statement({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <StatementPage statementId={id} />;
}

/** One statement: its words, context, source, archived copies, verification and history. */
export default function StatementRoute({ params }: { params: Promise<{ id: string }> }) {
  return (
    <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-6 px-4 py-10 sm:px-6">
      {/* The id is known at request time only: the shell is static, the statement comes after. */}
      <Suspense fallback={<p role="status">{fr.statement.loading}</p>}>
        <Statement params={params} />
      </Suspense>
    </main>
  );
}
