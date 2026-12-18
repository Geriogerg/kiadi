// What the contribution forms read and check before sending (roadmap S24). The API has the last
// word: these checks only spare a round trip, and a refusal of the API is said in French here.
import { fr } from "@/i18n/fr";
import { ApiError, type ProposalRefusal } from "@/lib/paroles";

// Every refusal of the contract has its sentence: a missing one fails the build.
const REFUSALS: Record<ProposalRefusal, string> = fr.contribution.refusals;

// The hosts a tweet is shown at, and the path of one: /<account>/status/<id>, or
// /i/web/status/<id>, an id without a leading zero; a photo or a video of the tweet is the tweet
// (as the API reads them, backend domain/x_addresses.py).
const TWEET_HOSTS = new Set(
  ["x.com", "twitter.com"].flatMap((site) => ["", "www.", "mobile."].map((at) => `${at}${site}`)),
);
const TWEET_PATH =
  /^\/(?:[A-Za-z0-9_]{1,15}|i\/web)\/status(?:es)?\/[1-9][0-9]{0,18}(?:\/(?:photo|video)\/[0-9]+)?\/?$/;

/** Whether an address is a tweet's on X (ADR-0034): its date and author are read from it. */
export function isTweetAddress(address: string): boolean {
  try {
    const url = new URL(address.trim());
    return TWEET_HOSTS.has(url.hostname) && TWEET_PATH.test(url.pathname);
  } catch {
    return false;
  }
}

// m:ss (any number of minutes) or h:mm:ss.
const MOMENT = /^(?:(\d{1,2}):([0-5]\d)|(\d{1,4})):([0-5]\d)$/;

/** A moment of an audio or a video, typed `m:ss` or `h:mm:ss`, in milliseconds; else null. */
export function parseMoment(text: string): number | null {
  const found = MOMENT.exec(text.trim());
  if (found === null) return null;
  const [, hours, minutes, onlyMinutes, seconds] = found;
  const total =
    Number(hours ?? 0) * 3600 + Number(minutes ?? onlyMinutes) * 60 + Number(seconds);
  return total * 1000;
}

/** A moment in milliseconds, written as it is typed (`1:05`, `1:02:03`); seconds rounded down. */
export function formatMoment(ms: number): string {
  const total = Math.floor(ms / 1000);
  const seconds = String(total % 60).padStart(2, "0");
  const minutes = Math.floor(total / 60) % 60;
  const hours = Math.floor(total / 3600);
  return hours > 0
    ? `${hours}:${String(minutes).padStart(2, "0")}:${seconds}`
    : `${minutes}:${seconds}`;
}

const SPOKEN = /^(\d{4})(?:-(0[1-9]|1[0-2])(?:-(0[1-9]|[12]\d|3[01]))?)?$/;

/** Whether a date is a year, a month or a day (`2026`, `2026-12`, `2026-12-01`). */
export function isSpokenDate(text: string): boolean {
  return SPOKEN.test(text.trim());
}

/** A refusal of a proposal: the field it names (`source.url`), why, and what to do. */
export interface Refused {
  field: string;
  reason: ProposalRefusal;
  message: string;
}

function isRefusal(word: string): word is ProposalRefusal {
  return Object.hasOwn(REFUSALS, word);
}

/**
 * What a refusal of a proposal (422) says. A refusal of the format of the contract (a value of
 * the wrong type) reads as a value that could not be read. Null for any other error.
 */
export function refusalOf(error: unknown): Refused | null {
  if (!(error instanceof ApiError) || error.status !== 422) return null;
  const issue = error.problem?.errors?.[0];
  if (issue === undefined) return null;
  const [first, ...rest] = issue.loc.map(String);
  const field = (first === "body" ? rest : [first, ...rest]).join(".");
  const reason = isRefusal(issue.type) ? issue.type : "malformed";
  return { field, reason, message: REFUSALS[reason] };
}
