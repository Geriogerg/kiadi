import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import * as resultPage from "@/app/recherche/[id]/page";
import SearchPage, * as searchPage from "@/app/recherche/page";
import ReportPage from "@/app/signaler/page";
import MethodologyPage from "@/app/methodologie/page";
import { fr } from "@/i18n/fr";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

afterEach(cleanup);

describe("the search pages", () => {
  // A page title ends up in the history, in bookmarks and in shared previews.
  it("never put the hypothesis in their title", () => {
    expect(searchPage.metadata.title).toBe(fr.search.title);
    expect(resultPage.metadata.title).toBe(fr.result.title);
    expect("generateMetadata" in resultPage).toBe(false);
    expect("generateMetadata" in searchPage).toBe(false);
  });

  it("the search page shows the form under one heading", () => {
    render(<SearchPage />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.search.title);
    expect(screen.getByRole("combobox", { name: fr.search.personLabel })).toBeDefined();
    expect(screen.getByRole("textbox", { name: fr.search.hypothesisLabel })).toBeDefined();
  });
});

describe("the methodology page", () => {
  it("explains the formula of the conclusion where the result links to", () => {
    const { container } = render(<MethodologyPage />);

    const section = container.querySelector("#conclusion");
    expect(section?.textContent).toContain(fr.methodology.conclusionTitle);
    expect(section?.textContent).toContain(fr.methodology.conclusionFormula[0]);
  });
});

describe("the report page", () => {
  it("says the form is not online yet", () => {
    render(<ReportPage />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.report.title);
    expect(screen.getByText(fr.report.placeholder)).toBeDefined();
  });
});
