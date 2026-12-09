import { describe, expect, it } from "vitest";
import { fr } from "@/i18n/fr";
import { formatPercent, formatSpoken, sourceHost } from "@/lib/format";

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
