import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MyContributions } from "@/components/my-contributions";
import { fr } from "@/i18n/fr";
import { forgetSession } from "@/lib/session";
import {
  batchContribution,
  CONTRIBUTION_ID,
  contributorDecision,
  DECISION_ID,
  json,
  personContribution,
  problem,
  statementContribution,
} from "../support/fixtures";
import { stubFetch } from "../support/fetch";

const { mine, statuses } = fr.contribution;

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  forgetSession();
});

describe("MyContributions", () => {
  it("lists the account's contributions, newest first, each with its status", async () => {
    const person = personContribution();
    stubFetch(() =>
      json({
        items: [person, statementContribution({ status: "awaiting_review" })],
        next_cursor: null,
      }),
    );
    render(<MyContributions />);

    const list = await screen.findByRole("list", { name: mine.title });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    const [first, second] = items;
    expect(within(first!).getByRole("link").getAttribute("href")).toBe(
      `/compte/contributions/${person.id}`,
    );
    expect(first!.textContent).toContain(mine.person(person.proposed_person.name));
    expect(first!.textContent).toContain(fr.contribution.person.waiting);
    expect(within(second!).getByRole("link", { name: mine.statement("Personne A") })).toBeTruthy();
    expect(within(second!).getByRole("link").getAttribute("href")).toBe(
      `/compte/contributions/${CONTRIBUTION_ID}`,
    );
    expect(second!.textContent).toContain(statuses.awaiting_review);
    expect(second!.textContent).toContain(statementContribution().text);
    expect(screen.queryByRole("button", { name: mine.more })).toBeNull();
  });

  // S37-a79: a batch is one line of the list, named by how many lines it keeps.
  it("lists a batch of entries as one line, with its count and its status", async () => {
    const batch = batchContribution({ status: "awaiting_review", entries: 4 });
    stubFetch(() => json({ items: [batch], next_cursor: null }));
    render(<MyContributions />);

    const list = await screen.findByRole("list", { name: mine.title });
    const [item] = within(list).getAllByRole("listitem");
    const named = within(item!).getByRole("link", { name: mine.batch(4) });
    expect(named.getAttribute("href")).toBe(`/compte/contributions/${batch.id}`);
    expect(item!.textContent).toContain(fr.contribution.batch.statuses.awaiting_review);
    expect(item!.querySelector("blockquote")).toBeNull();
  });

  // Review of S25c-1: the list labels each contribution as its page does: a published statement
  // hidden or removed by a moderator since, or one an appeal reopened.
  it("labels a statement moderated since, or reopened by an appeal, as its page does", async () => {
    const hidden = statementContribution({
      status: "published",
      decision: contributorDecision({ action: "hide" }),
    });
    const removed = statementContribution({
      status: "published",
      decision: contributorDecision({ action: "remove_legal" }),
    });
    const reopened = statementContribution({
      status: "awaiting_review",
      decision: contributorDecision(),
      appeal: {
        decision_id: DECISION_ID,
        explanation: "Les mots sont dans l’article, au deuxième paragraphe : relisez la page.",
        status: "open",
        created_at: "2026-12-20T08:00:00Z",
        decided_at: null,
      },
    });
    stubFetch(() => json({ items: [hidden, removed, reopened], next_cursor: null }));
    render(<MyContributions />);

    const list = await screen.findByRole("list", { name: mine.title });
    const [first, second, third] = within(list).getAllByRole("listitem");
    expect(first!.textContent).toContain(fr.contribution.moderated.hidden);
    expect(first!.textContent).not.toContain(statuses.published);
    expect(second!.textContent).toContain(fr.contribution.moderated.removed);
    expect(third!.textContent).toContain(fr.contribution.appeal.waiting);
    expect(third!.textContent).not.toContain(statuses.awaiting_review);
  });

  it("reads the next page when asked, and adds it under the first", async () => {
    const sent = stubFetch((request) =>
      request.url.includes("cursor=")
        ? json({ items: [personContribution()], next_cursor: null })
        : json({ items: [statementContribution()], next_cursor: "c/2" }),
    );
    render(<MyContributions />);

    fireEvent.click(await screen.findByRole("button", { name: mine.more }));

    const list = screen.getByRole("list", { name: mine.title });
    await vi.waitFor(() => expect(within(list).getAllByRole("listitem")).toHaveLength(2));
    expect(screen.queryByRole("button", { name: mine.more })).toBeNull();
    expect(sent.map((request) => request.url)).toEqual([
      "http://api.test/v1/contributions",
      "http://api.test/v1/contributions?cursor=c%2F2",
    ]);
  });

  it("offers to contribute when there is nothing yet", async () => {
    stubFetch(() => json({ items: [], next_cursor: null }));
    render(<MyContributions />);

    expect(await screen.findByText(mine.empty)).toBeTruthy();
    expect(screen.getByRole("link", { name: mine.start }).getAttribute("href")).toBe("/contribuer");
  });

  it.each([
    [problem(401), mine.signedOut],
    [problem(503), mine.unavailable],
  ])("says why the list cannot be shown (%#)", async (answer, message) => {
    stubFetch(() => answer.clone());
    render(<MyContributions />);

    expect(await screen.findByText(message)).toBeTruthy();
  });
});
