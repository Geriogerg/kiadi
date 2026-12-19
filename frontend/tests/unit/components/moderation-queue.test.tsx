import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ModerationQueue } from "@/components/moderation-queue";
import { fr } from "@/i18n/fr";
import { forgetSession, useSession } from "@/lib/session";
import { CONTRIBUTION_ID, CONTRIBUTOR, json, problem, queueItem } from "../support/fixtures";
import { stubFetch } from "../support/fetch";

const { moderation } = fr;
const { queue } = moderation;
const OTHER_ID = "77777777-7777-4777-8777-777777777777";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  forgetSession();
});

function page(items: ReturnType<typeof queueItem>[], extra: Record<string, unknown> = {}) {
  return json({ items, next_cursor: null, held_imports: 0, waiting_replies: 0, ...extra });
}

function SessionProbe() {
  return <output>{useSession().status}</output>;
}

describe("ModerationQueue", () => {
  it("lists the held contributions, oldest first, each with why the checks held it", async () => {
    stubFetch(() =>
      page([
        queueItem(),
        queueItem({
          id: OTHER_ID,
          person: null,
          account_deleted: true,
          held_for: ["some_code_the_site_does_not_know"],
        }),
      ]),
    );
    render(<ModerationQueue />);

    const list = await screen.findByRole("list", { name: queue.title });
    // The queue's own items: each holds a list of its own, the codes that held it.
    const [first, second] = [...list.querySelectorAll<HTMLElement>(":scope > li")];
    expect(within(first!).getByRole("link", { name: queue.statement("Personne A") })).toBeTruthy();
    expect(within(first!).getByRole("link").getAttribute("href")).toBe(
      `/moderation/contribution/${CONTRIBUTION_ID}`,
    );
    expect(first!.textContent).toContain(`@${CONTRIBUTOR}`);
    expect(first!.textContent).toContain(fr.contribution.checks.codes.outside_quotation_marks);
    expect(first!.textContent).toContain(queueItem().text);
    expect(first!.textContent).toContain(queue.proposedOn("18 décembre 2026"));
    expect(within(second!).getByRole("link", { name: queue.statementNoPerson })).toBeTruthy();
    expect(second!.textContent).toContain(queue.accountDeleted);
    // A code the site has no words for is shown as it is: the moderator still reads it.
    expect(second!.textContent).toContain("some_code_the_site_does_not_know");
  });

  it("says what the queue does not show: the held imports and the replies", async () => {
    stubFetch(() => page([], { held_imports: 2, waiting_replies: 1 }));
    render(<ModerationQueue />);

    expect(await screen.findByText(queue.empty)).toBeTruthy();
    expect(screen.getByText(queue.heldImports(2))).toBeTruthy();
    expect(screen.getByText(queue.waitingReplies(1))).toBeTruthy();
  });

  it("reads the next page when asked, and adds it under the first", async () => {
    const sent = stubFetch((request) =>
      request.url.includes("cursor=")
        ? page([queueItem({ id: OTHER_ID })])
        : json({
            items: [queueItem()],
            next_cursor: "c/2",
            held_imports: 0,
            waiting_replies: 0,
          }),
    );
    render(<ModerationQueue />);

    fireEvent.click(await screen.findByRole("button", { name: queue.more }));

    const list = screen.getByRole("list", { name: queue.title });
    await vi.waitFor(() => expect(list.querySelectorAll(":scope > li")).toHaveLength(2));
    expect(sent.map((request) => request.url)).toEqual([
      "http://api.test/v1/moderation/contributions",
      "http://api.test/v1/moderation/contributions?cursor=c%2F2",
    ]);
  });

  it("says the account is no longer a moderator's when the next page is refused", async () => {
    stubFetch((request) =>
      request.url.includes("cursor=")
        ? problem(403)
        : json({ items: [queueItem()], next_cursor: "c/2", held_imports: 0, waiting_replies: 0 }),
    );
    render(<ModerationQueue />);

    fireEvent.click(await screen.findByRole("button", { name: queue.more }));

    expect(await screen.findByText(moderation.forbidden)).toBeTruthy();
    expect(screen.queryByText(queue.moreError)).toBeNull();
  });

  it("asks to sign in when the session ended, and tells every reader", async () => {
    stubFetch(() => problem(401));
    render(
      <>
        <SessionProbe />
        <ModerationQueue />
      </>,
    );

    expect(await screen.findByText(moderation.signedOut)).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("signed-out");
  });

  it.each([
    [problem(403), moderation.forbidden],
    [problem(503), moderation.unavailable],
    [problem(500), queue.error],
  ])("says why the queue cannot be shown (%#)", async (answer, message) => {
    stubFetch(() => answer.clone());
    render(<ModerationQueue />);

    expect(await screen.findByText(message)).toBeTruthy();
  });
});
