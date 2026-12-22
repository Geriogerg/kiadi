// S25c: readers' feedback on stance labels, reviewed once by a moderator: kept for the
// evaluation, or dismissed, which erases its comment. The kept ones are listed on demand.
// Invented words, fictional persons.
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ModerationFeedback } from "@/components/moderation-feedback";
import { fr } from "@/i18n/fr";
import { forgetSession } from "@/lib/session";
import {
  FEEDBACK_ID,
  feedbackCase,
  json,
  OTHER_FEEDBACK_ID,
  problem,
  STATEMENT_ID,
} from "../support/fixtures";
import { stubFetch } from "../support/fetch";

const { moderation } = fr;
const texts = moderation.feedback;
const LIST = "http://api.test/v1/moderation/feedback";
const COMMENT = feedbackCase().comment ?? "";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  forgetSession();
});

function reviewed(outcome: "kept" | "dismissed") {
  return json({ feedback_id: FEEDBACK_ID, outcome, reviewed_at: "2026-12-22T09:00:00Z" });
}

describe("ModerationFeedback", () => {
  it("lists the feedback to review with the label shown, its method, the passage and the search", async () => {
    const bare = feedbackCase({
      id: OTHER_FEEDBACK_ID,
      suggested: null,
      comment: null,
      hypothesis: null,
      passage: { ...feedbackCase().passage, visibility: "hidden_moderated" },
    });
    const sent = stubFetch((request) =>
      request.url.includes("cursor")
        ? json({ items: [bare], next_cursor: null })
        : json({ items: [feedbackCase()], next_cursor: "f/2" }),
    );
    render(<ModerationFeedback />);

    const list = await screen.findByRole("list", { name: texts.waitingTitle });
    fireEvent.click(screen.getByRole("button", { name: moderation.queue.more }));
    await within(list).findByText(texts.noHypothesis);
    const [first, second] = within(list).getAllByRole("listitem");
    expect(first!.textContent).toContain(texts.of("Personne A"));
    const quote = first!.querySelector("blockquote");
    expect(quote?.textContent).toBe(feedbackCase().passage.text);
    expect(quote?.getAttribute("lang")).toBe("fr");
    expect(
      within(first!).getByRole("link", { name: texts.seeStatement }).getAttribute("href"),
    ).toBe(`/parole/${STATEMENT_ID}`);
    expect(first!.textContent).toContain(feedbackCase().hypothesis);
    expect(first!.textContent).toContain(fr.feedback.labels.supports);
    expect(first!.textContent).toContain(texts.method("nli", "nli-fictif@1", "nli.md@abc123"));
    expect(first!.textContent).toContain(fr.feedback.labels.contradicts);
    expect(first!.textContent).toContain(COMMENT);
    expect(first!.textContent).toContain(texts.sentOn("21 décembre 2026"));
    // A hidden passage is still read by the moderators, never linked.
    expect(within(second!).queryByRole("link", { name: texts.seeStatement })).toBeNull();
    expect(second!.textContent).toContain(moderation.visibilities.hidden_moderated);
    expect(second!.textContent).toContain(texts.noSuggestion);
    expect(second!.textContent).toContain(texts.noComment);
    expect(sent.map((request) => request.url)).toEqual([LIST, `${LIST}?cursor=f%2F2`]);
  });

  it("keeps a feedback for the evaluation, once", async () => {
    const sent = stubFetch((request) =>
      request.method === "POST"
        ? reviewed("kept")
        : json({ items: [feedbackCase()], next_cursor: null }),
    );
    render(<ModerationFeedback />);

    const entry = (await screen.findAllByRole("listitem"))[0]!;
    fireEvent.click(within(entry).getByRole("button", { name: texts.keep }));

    expect(await within(entry).findByText(texts.outcomes.kept, { exact: false })).toBeTruthy();
    expect(entry.textContent).toContain(texts.reviewedOn("22 décembre 2026"));
    expect(entry.textContent).toContain(COMMENT);
    expect(within(entry).queryByRole("button", { name: texts.keep })).toBeNull();
    expect(within(entry).queryByRole("button", { name: texts.dismiss })).toBeNull();
    const posted = sent.find((request) => request.method === "POST");
    expect(posted?.url).toBe(`${LIST}/${FEEDBACK_ID}/review`);
    expect(posted?.body).toEqual({ outcome: "kept" });
  });

  it("dismisses a feedback: its comment is no longer shown", async () => {
    stubFetch((request) =>
      request.method === "POST"
        ? reviewed("dismissed")
        : json({ items: [feedbackCase()], next_cursor: null }),
    );
    render(<ModerationFeedback />);

    const entry = (await screen.findAllByRole("listitem"))[0]!;
    fireEvent.click(within(entry).getByRole("button", { name: texts.dismiss }));

    expect(await within(entry).findByText(texts.outcomes.dismissed, { exact: false })).toBeTruthy();
    expect(entry.textContent).not.toContain(COMMENT);
    expect(entry.textContent).toContain(texts.noComment);
  });

  it("says a feedback was reviewed already, is gone, or could not be reviewed", async () => {
    for (const [answer, said] of [
      [
        problem(409, { errors: [{ type: "reviewed", loc: ["body", "outcome"], msg: "x" }] }),
        texts.already,
      ],
      [problem(404), texts.gone],
      [problem(500), texts.failed],
    ] as const) {
      stubFetch((request) =>
        request.method === "POST" ? answer : json({ items: [feedbackCase()], next_cursor: null }),
      );
      render(<ModerationFeedback />);
      const entry = (await screen.findAllByRole("listitem"))[0]!;
      fireEvent.click(within(entry).getByRole("button", { name: texts.keep }));
      expect((await within(entry).findByRole("alert")).textContent).toBe(said);
      cleanup();
      vi.unstubAllGlobals();
    }
  });

  it("lists the kept ones on demand, with their review and no buttons", async () => {
    const kept = feedbackCase({
      review: { outcome: "kept", reviewed_at: "2026-12-22T09:00:00Z" },
    });
    const sent = stubFetch((request) =>
      request.url.includes("outcome=kept")
        ? json({ items: [kept], next_cursor: null })
        : json({ items: [], next_cursor: null }),
    );
    render(<ModerationFeedback />);

    const views = await screen.findByRole("group", { name: texts.views });
    expect(
      within(views).getByRole("button", { name: texts.waiting }).getAttribute("aria-pressed"),
    ).toBe("true");
    expect(await screen.findByText(texts.empty)).toBeTruthy();
    fireEvent.click(within(views).getByRole("button", { name: texts.kept }));

    const list = await screen.findByRole("list", { name: texts.keptTitle });
    const [entry] = within(list).getAllByRole("listitem");
    expect(entry!.textContent).toContain(texts.outcomes.kept);
    expect(entry!.textContent).toContain(texts.reviewedOn("22 décembre 2026"));
    expect(within(entry!).queryByRole("button")).toBeNull();
    expect(
      within(views).getByRole("button", { name: texts.kept }).getAttribute("aria-pressed"),
    ).toBe("true");
    expect(sent.map((request) => request.url)).toEqual([LIST, `${LIST}?outcome=kept`]);
  });

  it("says the list could not be loaded, or that moderation is not available", async () => {
    stubFetch(() => problem(500));
    render(<ModerationFeedback />);
    expect((await screen.findByRole("alert")).textContent).toBe(texts.error);
    cleanup();

    stubFetch(() => problem(503));
    render(<ModerationFeedback />);
    expect((await screen.findByRole("alert")).textContent).toBe(moderation.unavailable);
  });

  it("asks a signed-out visitor to sign in, and refuses another account", async () => {
    stubFetch(() => problem(401));
    render(<ModerationFeedback />);
    expect(await screen.findByText(moderation.signedOut)).toBeTruthy();
    cleanup();

    stubFetch(() => problem(403));
    render(<ModerationFeedback />);
    expect(await screen.findByText(moderation.forbidden)).toBeTruthy();
  });
});
