// The version of the CGU (S19, ADR-0032, 11): the date docs/legal/pages/cgu.md prints, read when
// the site is built. A sign-up sends the version its page showed; the API refuses any other.
// Server side only.
import { readFileSync } from "node:fs";
import path from "node:path";

const CGU = path.join(process.cwd(), "..", "docs", "legal", "pages", "cgu.md");
const MONTHS = [
  "janvier",
  "février",
  "mars",
  "avril",
  "mai",
  "juin",
  "juillet",
  "août",
  "septembre",
  "octobre",
  "novembre",
  "décembre",
];
const VERSION = /^Version du (1er|\d{1,2}) (\p{L}+) (\d{4})\.$/mu;

/** The version a CGU document prints ("Version du 16 décembre 2026."), as `2026-12-16`. */
export function versionOf(document: string): string {
  const found = VERSION.exec(document);
  const month = found ? MONTHS.indexOf(found[2] ?? "") + 1 : 0;
  if (!found || month === 0) throw new Error("The CGU print no version (Version du …).");
  const day = found[1] === "1er" ? "1" : (found[1] ?? "");
  return `${found[3]}-${String(month).padStart(2, "0")}-${day.padStart(2, "0")}`;
}

/** The version of the CGU of this build. */
export function termsVersion(): string {
  return versionOf(readFileSync(CGU, "utf-8"));
}
