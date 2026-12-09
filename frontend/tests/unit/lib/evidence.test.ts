import { describe, expect, it } from "vitest";
import { cutEvidence } from "@/lib/evidence";

describe("cutEvidence", () => {
  it("cuts the text around its evidence", () => {
    expect(cutEvidence("Je soutiens cette réforme.", { start: 3, end: 11 })).toEqual({
      before: "Je ",
      evidence: "soutiens",
      after: " cette réforme.",
    });
  });

  // The API counts characters as Python does (code points), not UTF-16 units as JavaScript does.
  it("cuts by code points", () => {
    const text = "😀 d’accord 𝒜 oui";

    expect(cutEvidence(text, { start: 2, end: 10 })).toEqual({
      before: "😀 ",
      evidence: "d’accord",
      after: " 𝒜 oui",
    });
    expect(cutEvidence(text, { start: 11, end: 12 }).evidence).toBe("𝒜");
  });

  it("highlights nothing without evidence", () => {
    expect(cutEvidence("Un passage.", null)).toEqual({
      before: "Un passage.",
      evidence: "",
      after: "",
    });
  });

  it.each([
    { start: -1, end: 4 },
    { start: 4, end: 4 },
    { start: 6, end: 2 },
    { start: 0, end: 99 },
    { start: 0.5, end: 3 },
  ])("highlights nothing for a span outside the text: %o", (span) => {
    expect(cutEvidence("Un passage.", span)).toEqual({
      before: "Un passage.",
      evidence: "",
      after: "",
    });
  });
});
