// S25c: the open reports wait on their own desk, the priority categories first, each linked to
// the page where it is read and decided; a list never says who reported nor what they wrote.
// Invented words, fictional persons.
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ModerationReports } from "@/components/moderation-reports";
import { fr } from "@/i18n/fr";
import { forgetSession } from "@/lib/session";
import { json, OTHER_REPORT_ID, problem, REPORT_ID, reportItem } from "../support/fixtures";
import { stubFetch } from "../support/fetch";

const { moderation } = fr;
const texts = moderation.reports;
const LIST = "http://api.test/v1/moderation/reports";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  forgetSession();
});

describe("ModerationReports", () => {
  it("lists the open reports, each linked to its page, never who sent it", async () => {
    const unknown = reportItem({
      id: OTHER_REPORT_ID,
      category: "defamation",
      priority: false,
      status: "received",
      target_type: "passage",
      statement: null,
      person_name: null,
    });
    const sent = stubFetch((request) =>
      request.url.includes("cursor")
        ? json({ items: [unknown], next_cursor: null })
        : json({ items: [reportItem()], next_cursor: "r/2" }),
    );
    render(<ModerationReports />);

    const list = await screen.findByRole("list", { name: texts.title });
    fireEvent.click(screen.getByRole("button", { name: moderation.queue.more }));
    await within(list).findByRole("link", { name: texts.statementUnknown });
    const [first, second] = within(list).getAllByRole("listitem");
    const link = within(first!).getByRole("link", { name: texts.statement("Personne A") });
    expect(link.getAttribute("href")).toBe(`/moderation/signalement/${REPORT_ID}`);
    expect(first!.textContent).toContain(fr.report.categories.wrong_attribution);
    expect(first!.textContent).toContain(texts.priority);
    expect(first!.textContent).toContain(texts.receivedOn("21 décembre 2026"));
    expect(first!.textContent).toContain(texts.statuses.acknowledged);
    const quote = first!.querySelector("blockquote");
    expect(quote?.textContent).toBe(reportItem().statement?.text);
    expect(quote?.getAttribute("lang")).toBe("fr");
    expect(
      within(second!).getByRole("link", { name: texts.statementUnknown }).getAttribute("href"),
    ).toBe(`/moderation/signalement/${OTHER_REPORT_ID}`);
    expect(second!.textContent).toContain(fr.report.categories.defamation);
    expect(second!.textContent).not.toContain(texts.priority);
    expect(second!.textContent).toContain(texts.passage);
    expect(second!.textContent).toContain(texts.statuses.received);
    expect(sent.map((request) => request.url)).toEqual([LIST, `${LIST}?cursor=r%2F2`]);
  });

  it("says when no report waits for a decision", async () => {
    stubFetch(() => json({ items: [], next_cursor: null }));
    render(<ModerationReports />);

    expect(await screen.findByText(texts.empty)).toBeTruthy();
  });

  it("says the list could not be loaded, or that moderation is not available", async () => {
    stubFetch(() => problem(500));
    render(<ModerationReports />);
    expect((await screen.findByRole("alert")).textContent).toBe(texts.error);
    cleanup();

    stubFetch(() => problem(503));
    render(<ModerationReports />);
    expect((await screen.findByRole("alert")).textContent).toBe(moderation.unavailable);
  });

  it("asks a signed-out visitor to sign in, and refuses another account", async () => {
    stubFetch(() => problem(401));
    render(<ModerationReports />);
    expect(await screen.findByText(moderation.signedOut)).toBeTruthy();
    cleanup();

    stubFetch(() => problem(403));
    render(<ModerationReports />);
    expect(await screen.findByText(moderation.forbidden)).toBeTruthy();
  });
});
