// The public methodology document, docs/methodology.md, as the site shows it (roadmap S13).
// Read with a synchronous call, so that the page is rendered once, when the site is built
// (Next.js "predictable values"): the running server never needs the file.
import { readFileSync } from "node:fs";
import path from "node:path";
import { renderMarkdown } from "@/lib/markdown";

const DOCUMENT = path.join(process.cwd(), "..", "docs", "methodology.md");

/**
 * French typography: the space before `: ; ? ! % »` and after `«` never breaks. The document is
 * written with plain spaces, which an editor shows; the page gets the non-breaking ones.
 */
function french(source: string): string {
  return source.replace(/ ([:;?!%»])/g, " $1").replace(/« /g, "« ");
}

/** The HTML of the methodology document. Server side only. */
export function methodologyHtml(): string {
  return renderMarkdown(french(readFileSync(DOCUMENT, "utf-8")));
}
