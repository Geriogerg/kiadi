import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import * as resultPage from "@/app/recherche/[id]/page";
import SearchPage, * as searchPage from "@/app/recherche/page";
import ReportPage from "@/app/signaler/page";
import MethodologyPage, * as methodologyPage from "@/app/methodologie/page";
import * as statementPage from "@/app/parole/[id]/page";
import ReplyPage from "@/app/droit-de-reponse/page";
import { fr } from "@/i18n/fr";
import { json, METHODOLOGY } from "./support/fixtures";
import { stubFetch } from "./support/fetch";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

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
  it("shows the methodology document and the method in use", async () => {
    stubFetch(() => json(METHODOLOGY));
    const { container } = render(<MethodologyPage />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.methodology.title);
    // The conclusion of a search links here ("Voir la formule").
    expect(container.querySelector("h2#conclusion")).not.toBeNull();
    expect(
      screen.getByRole("heading", { level: 2, name: fr.methodology.live.title }),
    ).toBeDefined();
    expect(await screen.findByText("0123456789ab")).toBeDefined();
    expect(methodologyPage.metadata.title).toBe(fr.methodology.title);
  });
});

describe("the statement page", () => {
  // The words of a person never go into a page title either.
  it("has a fixed title", () => {
    expect(statementPage.metadata.title).toBe(fr.statement.title);
    expect("generateMetadata" in statementPage).toBe(false);
  });
});

describe("the right of reply page", () => {
  it("says the form is not online yet", () => {
    render(<ReplyPage />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.reply.title);
    expect(screen.getByText(fr.reply.placeholder)).toBeDefined();
    expect(screen.getByRole("link", { name: fr.reply.back }).getAttribute("href")).toBe(
      "/recherche",
    );
  });
});

describe("the report page", () => {
  it("says the form is not online yet", () => {
    render(<ReportPage />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.report.title);
    expect(screen.getByText(fr.report.placeholder)).toBeDefined();
  });
});
