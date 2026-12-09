// The legal pages of the site (roadmap S15): docs/legal/pages/<page>.md, rendered like the
// methodology (src/lib/methodology.ts) when the site is built. The documents name nobody: who
// publishes and hosts the site comes from the configuration (src/lib/config.ts), put in place
// of the `{{SITE_...}}` marks, and a value that is not set reads "[à compléter]".
import { readFileSync } from "node:fs";
import path from "node:path";
import { fr } from "@/i18n/fr";
import { siteIdentity } from "@/lib/config";
import { french, renderMarkdown } from "@/lib/markdown";

export const LEGAL_PAGES = ["mentions-legales", "confidentialite", "cgu", "contact-dsa"] as const;
export type LegalPage = (typeof LEGAL_PAGES)[number];

const DOCUMENTS = path.join(process.cwd(), "..", "docs", "legal", "pages");
const MARK = /\{\{([A-Z_]+)\}\}/g;

/** A value as plain text in a Markdown document: on one line, none of its signs is markup. */
function asText(value: string): string {
  return value
    .trim()
    .replace(/\s+/g, " ")
    .replace(/[!-/:-@[-`{-~]/g, "\\$&");
}

/** The HTML of a legal document, with who publishes the site. Server side only. */
export function legalHtml(page: LegalPage): string {
  const identity: Record<string, string | null> = siteIdentity();
  const source = readFileSync(path.join(DOCUMENTS, `${page}.md`), "utf-8");
  const filled = french(source).replace(MARK, (mark, name: string) =>
    // A mark this site does not know stays as written: a test of the documents refuses it.
    name in identity ? asText(identity[name] ?? fr.legal.missing) : mark,
  );
  return renderMarkdown(filled);
}
