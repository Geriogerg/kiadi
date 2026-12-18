import { describe, expect, it } from "vitest";
import { fr } from "@/i18n/fr";
import {
  formatPercent,
  formatDay,
  formatSpoken,
  isTweet,
  sourceHost,
  sourceKindLabel,
} from "@/lib/format";
import { TWEET_URL } from "../support/fixtures";

describe("formatSpoken", () => {
  // Never a day or a month that the source did not state.
  it("shows only the stated precision of a date", () => {
    expect(formatSpoken("2026")).toBe("2026");
    expect(formatSpoken("2026-11")).toBe("novembre 2026");
    expect(formatSpoken("2026-11-26")).toBe("26 novembre 2026");
    expect(formatSpoken("2026-03-01")).toBe("1er mars 2026");
  });

  it("says when the date is unknown or unreadable", () => {
    expect(formatSpoken(null)).toBe(fr.passage.dateUnknown);
    expect(formatSpoken("26/11/2026")).toBe(fr.passage.dateUnknown);
    expect(formatSpoken("2026-13")).toBe(fr.passage.dateUnknown);
  });
});

describe("formatPercent", () => {
  it("writes a share as French does", () => {
    expect(formatPercent(75)).toBe("75\u00a0%");
  });

  it("writes a confidence between 0 and 1 as a whole percentage", () => {
    expect(formatPercent(0.876, { ratio: true })).toBe("88\u00a0%");
  });
});

describe("sourceHost", () => {
  it("names the site of a source", () => {
    expect(sourceHost("https://www.assemblee-nationale.fr/dyn/17/comptes-rendus/x")).toBe(
      "assemblee-nationale.fr",
    );
  });

  it("gives nothing for an address it cannot read", () => {
    expect(sourceHost("pas une adresse")).toBeNull();
  });
});

describe("formatDay", () => {
  it("writes the day of an instant, in UTC", () => {
    expect(formatDay("2026-12-01T09:30:00Z")).toBe("1er décembre 2026");
    expect(formatDay("2026-11-27T23:59:59.123456+00:00")).toBe("27 novembre 2026");
  });
});

// A tweet is a social post at the address of a tweet on X (ADR-0034 point 14); invented handles
// and ids.
describe("isTweet", () => {
  it("knows a tweet by its kind and the address of a tweet on X", () => {
    for (const url of [
      TWEET_URL,
      "https://x.com/i/web/status/1890000000000000001",
      "https://twitter.com/compte_fictif/status/1890000000000000001",
      "https://www.x.com/compte_fictif/status/1890000000000000001/photo/1",
    ]) {
      expect(isTweet({ kind: "social_post", url }), url).toBe(true);
    }
  });

  it("knows no tweet in another kind of source, another address or another site", () => {
    expect(isTweet({ kind: "press_article", url: TWEET_URL })).toBe(false);
    for (const url of [
      "https://x.com/compte_fictif",
      "https://x.com/search?q=compte_fictif",
      "https://exemple.example/compte_fictif/status/1890000000000000001",
      "https://x.com.exemple.example/compte_fictif/status/1890000000000000001",
      // An id with a leading zero names no tweet, as the API reads it.
      "https://x.com/compte_fictif/status/0189000000000000000",
      "pas une adresse",
    ]) {
      expect(isTweet({ kind: "social_post", url }), url).toBe(false);
    }
  });
});

describe("sourceKindLabel", () => {
  it("names a tweet as such, and any other source by its kind", () => {
    expect(sourceKindLabel({ kind: "social_post", url: TWEET_URL })).toBe(fr.passage.tweet);
    expect(sourceKindLabel({ kind: "social_post", url: "https://exemple.example/post/1" })).toBe(
      fr.passage.sourceKinds.social_post,
    );
    expect(
      sourceKindLabel({ kind: "parliament_record", url: "https://exemple.example/seance/1" }),
    ).toBe(fr.passage.sourceKinds.parliament_record);
  });
});
