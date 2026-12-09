import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { StatementPage } from "@/components/statement-page";
import { fr } from "@/i18n/fr";
import {
  json,
  onPage,
  passageId,
  problem,
  revision,
  statement,
  STATEMENT_ID,
} from "../support/fixtures";
import { stubFetch, type Sent } from "../support/fetch";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.location.hash = "";
  // jsdom has no scrollIntoView: a test that defines one must not leave it to the others.
  delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView;
});

const HISTORY = `http://api.test/v1/statements/${STATEMENT_ID}/revisions`;
const STATEMENT = `http://api.test/v1/statements/${STATEMENT_ID}`;

/** The API of one statement: its page, then its history. */
function api(history: () => Response = () => json({ revisions: [revision(2), revision(1)] })) {
  return stubFetch((request: Sent) => (request.url === HISTORY ? history() : json(statement())));
}

describe("StatementPage", () => {
  it("loads the statement, then its history", async () => {
    const sent = api();
    render(<StatementPage statementId={STATEMENT_ID} />);

    expect(screen.getByRole("status").textContent).toBe(fr.statement.loading);
    expect(
      await screen.findByRole("heading", { level: 1, name: fr.statement.heading("Personne A") }),
    ).toBeDefined();
    await screen.findByText(onPage(fr.history.version(2)));
    const history = screen.getByRole("region", { name: fr.statement.historyTitle });
    expect(history.textContent).toContain(fr.history.version(1));
    expect(sent.map((request) => request.url)).toEqual([STATEMENT, HISTORY]);
  });

  it("marks the passage its address points to", async () => {
    api();
    window.location.hash = `#passage-${passageId(2)}`;
    const { container } = render(<StatementPage statementId={STATEMENT_ID} />);

    await screen.findByRole("heading", { level: 1 });
    expect(container.querySelector("[aria-current='true']")?.textContent).toBe("Deuxième passage.");
  });

  // The site keeps the page one came from in the document, hidden: a search result holds a
  // card with the same anchor as the passage of this page.
  it("brings its own marked passage into view, not a namesake elsewhere in the document", async () => {
    api();
    const scrolled: Element[] = [];
    Element.prototype.scrollIntoView = function scrollIntoView(this: Element) {
      scrolled.push(this);
    };
    const namesake = document.createElement("article");
    namesake.id = `passage-${passageId(2)}`;
    document.body.prepend(namesake);
    window.location.hash = `#passage-${passageId(2)}`;
    const { container } = render(<StatementPage statementId={STATEMENT_ID} />);

    await screen.findByRole("heading", { level: 1 });
    await waitFor(() => expect(scrolled.length).toBe(1));
    expect(scrolled[0]).toBe(container.querySelector("[aria-current='true']"));
    namesake.remove();
  });

  it.each([404, 422])("says that a statement is not public or unknown (%i)", async (status) => {
    const sent = stubFetch(() => problem(status));
    render(<StatementPage statementId="inconnue" />);

    expect((await screen.findByRole("alert")).textContent).toBe(fr.statement.notFound);
    expect(screen.getByRole("link", { name: fr.statement.backToSearch }).getAttribute("href")).toBe(
      "/recherche",
    );
    expect(sent.length).toBe(1);
  });

  it("says when the statement cannot be loaded", async () => {
    stubFetch(() => {
      throw new TypeError("network");
    });
    render(<StatementPage statementId={STATEMENT_ID} />);

    expect((await screen.findByRole("alert")).textContent).toBe(onPage(fr.statement.error));
  });

  it("keeps the statement on screen when its history cannot be loaded", async () => {
    api(() => problem(500));
    render(<StatementPage statementId={STATEMENT_ID} />);

    expect((await screen.findByRole("alert")).textContent).toBe(fr.statement.historyError);
    expect(screen.getByRole("heading", { level: 1 })).toBeDefined();
    expect(screen.getByRole("region", { name: fr.statement.sourceTitle })).toBeDefined();
  });
});
