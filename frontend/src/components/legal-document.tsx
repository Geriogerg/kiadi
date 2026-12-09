import Link from "next/link";
import { link } from "@/components/styles";
import { fr } from "@/i18n/fr";
import { legalHtml, type LegalPage } from "@/lib/legal";

/**
 * A legal page of the site: its document (docs/legal/pages), rendered when the site is built,
 * with who publishes the site from the configuration (roadmap S15). Server side only.
 */
export function LegalDocument({ page }: { page: LegalPage }) {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-8 px-6 py-10">
      {/* Our own document; raw HTML in it is escaped by the renderer (src/lib/markdown.ts). */}
      <div className="prose" dangerouslySetInnerHTML={{ __html: legalHtml(page) }} />
      <p>
        <Link href="/" className={link}>
          {fr.legal.backHome}
        </Link>
      </p>
    </main>
  );
}
