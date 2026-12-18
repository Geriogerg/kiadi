import { describe, expect, it } from "vitest";
import { fr } from "@/i18n/fr";
import {
  formatMoment,
  isSpokenDate,
  isTweetAddress,
  parseMoment,
  refusalOf,
} from "@/lib/contributions";
import { ApiError, type Problem } from "@/lib/paroles";
import { TWEET_URL } from "../support/fixtures";

function refused(status: number, errors: { loc: (string | number)[]; type: string }[]): ApiError {
  const problem: Problem = {
    type: "about:blank",
    title: "Error",
    status,
    instance: "/v1/contributions",
    detail: null,
    request_id: null,
    errors: errors.map((error) => ({ ...error, msg: "a sentence for developers" })),
    retry_after_s: null,
    existing_id: null,
  };
  return new ApiError(status, problem);
}

describe("isTweetAddress", () => {
  it("knows the address of a tweet as the API reads it", () => {
    for (const url of [
      TWEET_URL,
      "https://twitter.com/compte_fictif/status/1890000000000000001",
      "https://mobile.x.com/i/web/status/1890000000000000001",
      "https://x.com/compte_fictif/status/1890000000000000001/photo/1",
    ]) {
      expect(isTweetAddress(url), url).toBe(true);
    }
  });

  it("does not take another page of X, nor another site, for a tweet", () => {
    for (const url of [
      "https://x.com/compte_fictif",
      "https://x.com/compte_fictif/status/0123",
      "https://notx.com/compte_fictif/status/1890000000000000001",
      "https://journal.example/x.com/compte_fictif/status/1890000000000000001",
      "pas une adresse",
    ]) {
      expect(isTweetAddress(url), url).toBe(false);
    }
  });
});

describe("a moment of an audio or a video", () => {
  it("is typed in minutes and seconds, or with its hours", () => {
    expect(parseMoment("0:00")).toBe(0);
    expect(parseMoment(" 1:05 ")).toBe(65_000);
    expect(parseMoment("75:30")).toBe(4_530_000);
    expect(parseMoment("1:02:03")).toBe(3_723_000);
  });

  it("is refused in any other form", () => {
    for (const text of ["", "65", "1:5", "1:60", "1:00:60", "-1:00", "1,5:00", "1:02:03:04"]) {
      expect(parseMoment(text), text).toBeNull();
    }
  });

  it("is written back as it is typed", () => {
    expect(formatMoment(65_000)).toBe("1:05");
    expect(formatMoment(3_723_000)).toBe("1:02:03");
    expect(formatMoment(4_530_400)).toBe("1:15:30");
  });
});

describe("isSpokenDate", () => {
  it("takes a year, a month or a day, as precise as the source", () => {
    for (const text of ["2026", "2026-12", "2026-12-01"]) expect(isSpokenDate(text)).toBe(true);
    for (const text of ["26", "2026-1", "2026-13", "2026-12-32", "01/12/2026"]) {
      expect(isSpokenDate(text), text).toBe(false);
    }
  });
});

describe("refusalOf", () => {
  it("reads the field a refusal names, why, and what to do in French", () => {
    expect(
      refusalOf(refused(422, [{ loc: ["body", "source", "url"], type: "not_public" }])),
    ).toEqual({
      field: "source.url",
      reason: "not_public",
      message: fr.contribution.refusals.not_public,
    });
    expect(
      refusalOf(refused(422, [{ loc: ["body", "timestamp", "end_ms"], type: "moment_reversed" }])),
    ).toMatchObject({ field: "timestamp.end_ms", reason: "moment_reversed" });
  });

  it("reads a refusal of the format of the contract as a value it could not read", () => {
    expect(refusalOf(refused(422, [{ loc: ["body", "language"], type: "string_type" }]))).toEqual({
      field: "language",
      reason: "malformed",
      message: fr.contribution.refusals.malformed,
    });
  });

  it("reads nothing in any other error", () => {
    expect(refusalOf(refused(409, [{ loc: ["body", "terms_version"], type: "outdated" }]))).toBe(
      null,
    );
    expect(refusalOf(new ApiError(422))).toBeNull();
    expect(refusalOf(new Error("réseau"))).toBeNull();
  });
});
