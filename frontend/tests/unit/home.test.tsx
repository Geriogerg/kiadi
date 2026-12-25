import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import HomePage, { CoveredPersons } from "@/app/page";
import { fr } from "@/i18n/fr";
import { covered, json, PERSON_ID, problem } from "./support/fixtures";
import { stubFetch } from "./support/fetch";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("next/server", () => ({ connection: () => Promise.resolve() }));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

// S36: the search is the home page.
describe("HomePage", () => {
  it("shows the search form under one heading", () => {
    stubFetch(() => problem(503));
    render(<HomePage />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.home.title);
    expect(screen.getByText(fr.home.intro)).toBeDefined();
    expect(screen.getByRole("combobox", { name: fr.search.personLabel })).toBeDefined();
    expect(screen.getByRole("textbox", { name: fr.search.hypothesisLabel })).toBeDefined();
  });
});

describe("the persons of the home page", () => {
  const show = async () => render(<>{await CoveredPersons()}</>);

  it("are the most covered ones, with a link to all of them", async () => {
    const sent = stubFetch(() =>
      json({ persons: [covered(PERSON_ID, "Personne A", 12, "Parti fictif")], total: 20 }),
    );
    await show();

    expect(screen.getByRole("region", { name: fr.home.persons })).toBeDefined();
    expect(screen.getByRole("link", { name: "Personne A" })).toBeDefined();
    expect(screen.getByRole("link", { name: fr.home.allPersons(20) }).getAttribute("href")).toBe(
      "/personnes",
    );
    expect(sent.map((request) => request.url)).toEqual([
      "http://api.test/v1/persons/covered?limit=6",
    ]);
  });

  // The form does not need them: the page stays whole without them.
  it.each([
    ["the API cannot answer", () => problem(503)],
    ["nobody is covered yet", () => json({ persons: [], total: 0 })],
  ])("are left out when %s", async (_, answer) => {
    stubFetch(answer);
    const { container } = await show();

    expect(container.innerHTML).toBe("");
  });
});
