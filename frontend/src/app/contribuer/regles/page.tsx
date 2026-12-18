import type { Metadata } from "next";
import Link from "next/link";
import { link } from "@/components/styles";
import { fr } from "@/i18n/fr";
import { contributionRulesHtml } from "@/lib/contribution-rules";

export const metadata: Metadata = {
  title: fr.contribution.rules.title,
};

/** The rules of the contributions (docs/contribuer.md), rendered when the site is built. */
export default function RulesPage() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-8 px-6 py-10">
      {/* Our own document; raw HTML in it is escaped by the renderer (src/lib/markdown.ts). */}
      <div className="prose" dangerouslySetInnerHTML={{ __html: contributionRulesHtml() }} />
      <p>
        <Link href="/contribuer" className={link}>
          {fr.contribution.rules.start}
        </Link>
      </p>
    </main>
  );
}
