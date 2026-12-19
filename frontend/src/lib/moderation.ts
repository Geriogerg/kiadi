// What the moderation pages share (S25): a check's code in words, and why the API refused.
import { fr } from "@/i18n/fr";
import { ApiError } from "@/lib/paroles";

const CODES: Record<string, string> = fr.contribution.checks.codes;

/** The longest facts, or ground, of a decision the API takes (domain/moderation.py). */
export const REASON_MAX_CHARS = 5000;

/**
 * A check's code in the words a contributor reads; a code the site has no words for (one the
 * API keeps for the moderation) is shown as it is, so the moderator still reads it.
 */
export function codeInWords(code: string): string {
  return Object.hasOwn(CODES, code) ? (CODES[code] ?? code) : code;
}

/**
 * Every reason a check found, in words: its code, then the other codes the words' check found
 * (a cut quote may also be outside quotation marks).
 */
export function reasonsInWords(code: string, also: readonly unknown[] = []): string {
  const others = also.filter((each): each is string => typeof each === "string");
  return [code, ...others].map(codeInWords).join(" ");
}

/** The other codes a stored check keeps in its details, if any. */
export function alsoOf(details: Record<string, unknown>): readonly unknown[] {
  const also = details["also"];
  return Array.isArray(also) ? also : [];
}

/** Why a moderation page cannot show what it asked for. */
export type ModerationFailure =
  | { kind: "signed-out" }
  | { kind: "forbidden" }
  | { kind: "missing" }
  | { kind: "failed"; message: string };

export function moderationFailure(error: unknown, otherwise: string): ModerationFailure {
  if (!(error instanceof ApiError)) return { kind: "failed", message: otherwise };
  if (error.status === 401) return { kind: "signed-out" };
  if (error.status === 403) return { kind: "forbidden" };
  if (error.status === 404 || error.status === 422) return { kind: "missing" };
  if (error.status === 503) return { kind: "failed", message: fr.moderation.unavailable };
  return { kind: "failed", message: otherwise };
}
