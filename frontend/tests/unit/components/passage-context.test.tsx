import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PassageContext } from "@/components/passage-context";
import { fr } from "@/i18n/fr";
import { json, passageId, problem, statement, STATEMENT_ID } from "../support/fixtures";
import { stubFetch } from "../support/fetch";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function open(): HTMLElement {
  const button = screen.getByRole("button", { name: fr.context.showLabel(2) });
  fireEvent.click(button);
  return button;
}

describe("PassageContext", () => {
  it("loads nothing until asked", () => {
    const sent = stubFetch(() => json(statement()));
    render(<PassageContext statementId={STATEMENT_ID} passageId={passageId(2)} rank={2} />);

    expect(sent).toEqual([]);
    expect(
      screen.getByRole("button", { name: fr.context.showLabel(2) }).getAttribute("aria-expanded"),
    ).toBe("false");
  });

  it("shows what was said just before and just after, with who said it", async () => {
    const sent = stubFetch(() => json(statement()));
    render(<PassageContext statementId={STATEMENT_ID} passageId={passageId(1)} rank={2} />);

    const button = open();

    const before = await screen.findByRole("group", { name: fr.context.before });
    const after = screen.getByRole("group", { name: fr.context.after });
    expect(
      within(before)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual([
      `${fr.context.speaker("Personne B")} Question posée avant.`,
      `${fr.context.speaker("Personne C")} Remarque juste avant.`,
    ]);
    expect(after.textContent).toContain("Deuxième passage.");
    expect(button.getAttribute("aria-expanded")).toBe("true");
    expect(button.textContent).toBe(fr.context.hide);
    expect(sent.map((request) => request.url)).toEqual([
      `http://api.test/v1/statements/${STATEMENT_ID}`,
    ]);
  });

  it("hides the context again without loading it twice", async () => {
    const sent = stubFetch(() => json(statement()));
    render(<PassageContext statementId={STATEMENT_ID} passageId={passageId(2)} rank={2} />);

    const button = open();
    await screen.findByRole("group", { name: fr.context.before });
    fireEvent.click(button);
    expect(screen.queryByRole("group", { name: fr.context.before })).toBeNull();
    fireEvent.click(button);

    expect(await screen.findByRole("group", { name: fr.context.before })).toBeDefined();
    expect(sent).toHaveLength(1);
  });

  it("says when there is nothing around", async () => {
    const alone = statement();
    alone.passages = alone.passages.slice(0, 1);
    alone.context = { before: [], after: [] };
    stubFetch(() => json(alone));
    render(<PassageContext statementId={STATEMENT_ID} passageId={passageId(1)} rank={2} />);

    open();

    expect(await screen.findByText(fr.context.none)).toBeDefined();
  });

  it("says when the context could not be loaded, and tries again when asked again", async () => {
    let failing = true;
    const sent = stubFetch(() => (failing ? problem(404) : json(statement())));
    render(<PassageContext statementId={STATEMENT_ID} passageId={passageId(2)} rank={2} />);

    const button = open();
    expect((await screen.findByRole("alert")).textContent).toBe(fr.context.error);
    failing = false;
    fireEvent.click(button);
    fireEvent.click(button);

    expect(await screen.findByRole("group", { name: fr.context.before })).toBeDefined();
    expect(sent).toHaveLength(2);
  });
});
