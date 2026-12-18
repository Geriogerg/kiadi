// @vitest-environment node
import { describe, expect, it } from "vitest";
import { termsVersion, versionOf } from "@/lib/terms";

// S19: a sign-up sends the version of the CGU its page showed (docs/legal/pages/cgu.md); the API
// refuses any other (409). The backend keeps the same date (domain/accounts.py, its own test).
describe("the version of the CGU", () => {
  it("is the date the CGU print", () => {
    expect(termsVersion()).toBe("2026-12-18");
  });

  it("reads a French date, the first of a month included", () => {
    expect(versionOf("> Projet.\n\nVersion du 1er janvier 2027.\n\n## Objet")).toBe("2027-01-01");
    expect(versionOf("Version du 9 août 2027.")).toBe("2027-08-09");
  });

  it("refuses a document without its version", () => {
    expect(() => versionOf("## Objet")).toThrow(/version/i);
    expect(() => versionOf("Version du 31 brumaire 2027.")).toThrow(/version/i);
  });
});
