// The rules of the contributions, docs/contribuer.md, as the site shows them (roadmap S24). Read
// with a synchronous call, so that the page is rendered once, when the site is built: the
// running server never needs the file.
import { readFileSync } from "node:fs";
import path from "node:path";
import { french, renderMarkdown } from "@/lib/markdown";

const DOCUMENT = path.join(process.cwd(), "..", "docs", "contribuer.md");

/** The HTML of the rules of the contributions. Server side only. */
export function contributionRulesHtml(): string {
  return renderMarkdown(french(readFileSync(DOCUMENT, "utf-8")));
}
