import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { PersonHeader } from "@/components/person-header";
import { fr } from "@/i18n/fr";
import type { PersonDetail } from "@/lib/paroles";
import { onPage, PERSON, PERSON_ID } from "../support/fixtures";

afterEach(cleanup);

const FULL: PersonDetail = {
  ...PERSON,
  affiliations: [
    {
      label: "Ancien parti fictif",
      wikidata_qid: null,
      role: "member",
      start: "2010",
      end: "2015",
    },
    { label: "Parti fictif", wikidata_qid: null, role: "member", start: "2020", end: null },
    { label: "Députée fictive", wikidata_qid: null, role: "position", start: "2017-06", end: null },
    { label: "Maire fictive", wikidata_qid: null, role: "position", start: null, end: null },
  ],
};

describe("PersonHeader", () => {
  it("names the person, their current party and where their identity comes from", () => {
    render(<PersonHeader person={FULL} />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Personne A");
    expect(screen.getByText(onPage(fr.profile.party("Parti fictif")))).toBeDefined();
    const wikidata = screen.getByRole("link", { name: fr.profile.wikidata });
    expect(wikidata.getAttribute("href")).toBe("https://www.wikidata.org/wiki/Q100000001");
  });

  it("lists every affiliation with the dates that are known, and no other", () => {
    render(<PersonHeader person={FULL} />);

    const items = screen.getAllByRole("listitem").map((item) => item.textContent);
    expect(items).toEqual([
      onPage(`Ancien parti fictif${fr.profile.period("2010", "2015")}`),
      onPage(`Parti fictif${fr.profile.period("2020", null)}`),
      onPage(`Députée fictive${fr.profile.period("juin 2017", null)}`),
      "Maire fictive",
    ]);
  });

  it("says how much of the person the corpus holds", () => {
    render(<PersonHeader person={FULL} />);

    expect(
      screen.getByText(onPage(fr.profile.coverage(12, 30, "2024", "10 mars 2026"))),
    ).toBeDefined();
  });

  it("says so when the corpus holds nothing, or a single day", () => {
    const { rerender } = render(
      <PersonHeader
        person={{
          ...PERSON,
          party: null,
          wikidata_qid: null,
          coverage: { statements: 0, passages: 0, first_date: null, last_date: null },
        }}
      />,
    );

    expect(screen.getByText(fr.profile.noCoverage)).toBeDefined();
    expect(screen.queryByRole("link", { name: fr.profile.wikidata })).toBeNull();
    expect(screen.queryByRole("list")).toBeNull();

    rerender(
      <PersonHeader
        person={{
          ...PERSON,
          coverage: {
            statements: 1,
            passages: 1,
            first_date: "2026-03-10",
            last_date: "2026-03-10",
          },
        }}
      />,
    );
    expect(
      screen.getByText(onPage(fr.profile.coverage(1, 1, "10 mars 2026", "10 mars 2026"))),
    ).toBeDefined();
    expect(fr.profile.coverage(1, 1, "10 mars 2026", "10 mars 2026")).not.toContain(" au ");
  });

  // ADR-0034 point 15: the accounts the team checked, then those only Wikidata gives, marked.
  // Invented handles.
  it("lists the person's accounts on X, marks those only Wikidata gives, or shows none", () => {
    const { rerender } = render(
      <PersonHeader
        person={{
          ...FULL,
          x_accounts: [
            { handle: "compte_fictif", checked: true },
            { handle: "Autre_Fictif", checked: false },
          ],
        }}
      />,
    );

    const list = screen.getByRole("list", { name: fr.profile.xAccounts.title });
    const items = within(list).getAllByRole("listitem");
    expect(items.map((item) => item.textContent)).toEqual([
      "@compte_fictif",
      onPage(`@Autre_Fictif${fr.profile.xAccounts.unchecked}`),
    ]);
    for (const [item, handle] of [
      [items[0]!, "compte_fictif"],
      [items[1]!, "Autre_Fictif"],
    ] as const) {
      const account = within(item).getByRole("link", { name: `@${handle}` });
      expect(account.getAttribute("href")).toBe(`https://x.com/${handle}`);
      expect(account.getAttribute("rel")?.split(" ")).toEqual(
        expect.arrayContaining(["noopener", "noreferrer"]),
      );
    }
    expect(
      screen.getByRole("link", { name: fr.profile.xAccounts.method }).getAttribute("href"),
    ).toBe("/methodologie#tweets");

    rerender(<PersonHeader person={FULL} />);
    expect(screen.queryByRole("list", { name: fr.profile.xAccounts.title })).toBeNull();
    expect(screen.queryByText(fr.profile.xAccounts.title)).toBeNull();
    expect(screen.queryByRole("link", { name: fr.profile.xAccounts.method })).toBeNull();
  });

  it("links to a search about this person", () => {
    render(<PersonHeader person={FULL} />);

    expect(screen.getByRole("link", { name: fr.profile.search }).getAttribute("href")).toBe(
      `/recherche?personne=${PERSON_ID}`,
    );
  });
});
