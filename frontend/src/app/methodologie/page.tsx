import type { Metadata } from "next";
import Link from "next/link";
import { MethodInUse } from "@/components/method-in-use";
import { link } from "@/components/styles";
import { fr } from "@/i18n/fr";
import { methodologyHtml } from "@/lib/methodology";

export const metadata: Metadata = {
  title: fr.methodology.title,
};

/**
 * The methodology: the public document (docs/methodology.md), rendered when the site is built,
 * and the method the server uses now, read from the API. The conclusion of a search links to
 * the section `#conclusion` of the document.
 */
export default function MethodologyPage() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-8 px-6 py-10">
      {/* Our own document; raw HTML in it is escaped by the renderer (src/lib/markdown.ts). */}
      <div className="prose" dangerouslySetInnerHTML={{ __html: methodologyHtml() }} />
      <MethodInUse />
      <p>
        <Link href="/" className={link}>
          {fr.methodology.backHome}
        </Link>
      </p>
    </main>
  );
}
