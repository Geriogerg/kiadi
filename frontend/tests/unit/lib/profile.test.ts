import { describe, expect, it } from "vitest";
import { profileHref, readFilters, NO_FILTERS } from "@/lib/profile";
import { PERSON_ID } from "../support/fixtures";

describe("the filters of a profile, in its address", () => {
  it("are read from the query", () => {
    expect(
      readFilters({ theme: "retraites", du: "2026-01-01", au: "2026-03-10", curseur: "abc_DEF-1" }),
    ).toEqual({ theme: "retraites", from: "2026-01-01", to: "2026-03-10", cursor: "abc_DEF-1" });
    expect(readFilters({})).toEqual(NO_FILTERS);
  });

  it.each([
    [{ theme: "Retraites !" }],
    [{ theme: "a".repeat(41) }],
    [{ theme: ["retraites", "sante"] }],
    [{ theme: "" }],
    [{ du: "2026-13-01" }],
    [{ du: "2026-02-30" }],
    [{ au: "10/03/2026" }],
    [{ au: "2026" }],
    [{ du: "" }],
    [{ curseur: "abc def" }],
    [{ curseur: "é" }],
    [{ curseur: "a".repeat(201) }],
    [{ autre: "valeur" }],
  ])("drop a value that cannot be one: %j", (query) => {
    expect(readFilters(query)).toEqual(NO_FILTERS);
  });

  it("drop a period that ends before it starts", () => {
    expect(readFilters({ theme: "sante", du: "2026-03-11", au: "2026-03-10" })).toEqual({
      ...NO_FILTERS,
      theme: "sante",
    });
  });

  it("are written to the address of the profile, the empty ones left out", () => {
    expect(profileHref(PERSON_ID)).toBe(`/personne/${PERSON_ID}`);
    expect(
      profileHref(PERSON_ID, {
        theme: "retraites",
        from: "2026-01-01",
        to: "2026-03-10",
        cursor: "abc",
      }),
    ).toBe(`/personne/${PERSON_ID}?theme=retraites&du=2026-01-01&au=2026-03-10&curseur=abc`);
    expect(profileHref(PERSON_ID, { ...NO_FILTERS, to: "2026-03-10" })).toBe(
      `/personne/${PERSON_ID}?au=2026-03-10`,
    );
  });
});
