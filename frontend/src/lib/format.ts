// How dates, shares and sources are written in French (roadmap S12).
import { fr } from "@/i18n/fr";
import type { SourceKind } from "@/lib/paroles";

const SPOKEN = /^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$/;

/**
 * A date as the source stated it: `2026`, `2026-11` or `2026-11-26` from the API. Only the parts
 * given are shown: never a day or a month the source did not state.
 */
export function formatSpoken(spoken: string | null): string {
  const parts = spoken === null ? null : SPOKEN.exec(spoken);
  if (!parts) return fr.passage.dateUnknown;
  const [, year, month, day] = parts;
  if (month === undefined) return `${year}`;
  const name = fr.months[Number(month) - 1];
  if (name === undefined) return fr.passage.dateUnknown;
  if (day === undefined) return `${name} ${year}`;
  const number = Number(day);
  if (number < 1 || number > 31) return fr.passage.dateUnknown;
  return `${number === 1 ? fr.firstDay : number} ${name} ${year}`;
}

/** The day of an instant (`2026-12-01T09:30:00Z`), in UTC: when a version or a copy was made. */
export function formatDay(instant: string): string {
  const time = Date.parse(instant);
  if (Number.isNaN(time)) return fr.passage.dateUnknown;
  return formatSpoken(new Date(time).toISOString().slice(0, 10));
}

/** A whole percentage with its non-breaking space; `ratio` reads a value between 0 and 1. */
export function formatPercent(value: number, options: { ratio?: boolean } = {}): string {
  return `${Math.round(options.ratio ? value * 100 : value)}\u00a0%`;
}

/** The site of a source, without `www.`; null for an address that cannot be read. */
export function sourceHost(url: string): string | null {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return null;
  }
}

// The hosts a tweet is shown at, and the path of one: /<account>/status/<id>, or
// /i/web/status/<id>, an id without a leading zero; a photo or a video of the tweet is the tweet
// (as the API reads them, backend domain/x_addresses.py).
const TWEET_HOSTS = new Set(
  ["x.com", "twitter.com"].flatMap((site) => ["", "www.", "mobile."].map((at) => `${at}${site}`)),
);
const TWEET_PATH =
  /^\/(?:[A-Za-z0-9_]{1,15}|i\/web)\/status(?:es)?\/[1-9][0-9]{0,18}(?:\/(?:photo|video)\/[0-9]+)?\/?$/;

/** Whether a source is a tweet: a social post at the address of a tweet on X (ADR-0034). */
export function isTweet(source: { kind: SourceKind; url: string }): boolean {
  if (source.kind !== "social_post") return false;
  try {
    const url = new URL(source.url);
    return TWEET_HOSTS.has(url.hostname) && TWEET_PATH.test(url.pathname);
  } catch {
    return false;
  }
}

/** The kind of a source in words; a tweet is named as such. */
export function sourceKindLabel(source: { kind: SourceKind; url: string }): string {
  return isTweet(source) ? fr.passage.tweet : fr.passage.sourceKinds[source.kind];
}
