import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Activity } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ModerationQueue } from "@/components/moderation-queue";
import { fr } from "@/i18n/fr";
import { forgetSession, useSession } from "@/lib/session";
import {
  APPEAL_ID,
  BATCH_ID,
  batchItem,
  CONTRIBUTION_ID,
  CONTRIBUTOR,
  IMPORT_ID,
  importItem,
  json,
  PERSON_ID,
  problem,
  PROPOSED_PERSON_ID,
  PROPOSED_QID,
  proposedPerson,
  queueItem,
  statementAppeal,
} from "../support/fixtures";
import { stubFetch, type Sent } from "../support/fetch";

const { moderation } = fr;
const { queue, persons, summary, batches, imports } = moderation;
const OTHER_ID = "77777777-7777-4777-8777-777777777777";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  forgetSession();
});

function page(items: ReturnType<typeof queueItem>[]) {
  return json({ items, next_cursor: null });
}

const NOTHING = {
  held: 0,
  persons: 0,
  statement_appeals: 0,
  open_reports: 0,
  priority_reports: 0,
  unreviewed_feedback: 0,
  held_imports: 0,
  waiting_replies: 0,
  batches: 0,
};

function personsPage(items: ReturnType<typeof proposedPerson>[], next: string | null = null) {
  return json({ items, next_cursor: next });
}

function appealsPage(items: ReturnType<typeof statementAppeal>[], next: string | null = null) {
  return json({ items, next_cursor: next });
}

const HELD = "/v1/moderation/contributions";
const PERSONS = "/v1/moderation/persons";
const APPEALS = "/v1/moderation/appeals";
const QUEUE = "/v1/moderation/queue";
const BATCHES = "/v1/moderation/batches";
const IMPORTS = "/v1/moderation/imports";

/**
 * Each list answers by its path: the held contributions `held`, the proposed persons `proposed`
 * the appeals of hidden statements `appeals` and the batches `lots` (none by default); the
 * counts `counted` (nothing waits, by default).
 */
function lists(
  held: (request: Sent) => Response,
  proposed: (request: Sent) => Response = () => personsPage([]),
  appeals: (request: Sent) => Response = () => appealsPage([]),
  counted: (request: Sent) => Response = () => json(NOTHING),
  lots: (request: Sent) => Response = () => json({ items: [], next_cursor: null }),
  imported: (request: Sent) => Response = () => json({ items: [], next_cursor: null }),
) {
  return stubFetch((request) => {
    if (request.url.includes(QUEUE)) return counted(request);
    if (request.url.includes(BATCHES)) return lots(request);
    if (request.url.includes(IMPORTS)) return imported(request);
    if (request.url.includes(PERSONS)) return proposed(request);
    if (request.url.includes(APPEALS)) return appeals(request);
    if (request.url.includes(HELD)) return held(request);
    throw new Error(`unexpected request ${request.url}`);
  });
}

function SessionProbe() {
  return <output>{useSession().status}</output>;
}

describe("ModerationQueue", () => {
  it("lists the held contributions, oldest first, each with why the checks held it", async () => {
    lists(() =>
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

  it("flags a contribution and a person that an appeal reopened (S25c)", async () => {
    lists(
      () => page([queueItem({ appealed: true }), queueItem({ id: OTHER_ID })]),
      () => personsPage([proposedPerson({ appealed: true })]),
    );
    render(<ModerationQueue />);

    const list = await screen.findByRole("list", { name: queue.title });
    const [first, second] = [...list.querySelectorAll<HTMLElement>(":scope > li")];
    expect(first!.textContent).toContain(queue.appealed);
    expect(second!.textContent).not.toContain(queue.appealed);
    const people = await screen.findByRole("list", { name: persons.title });
    expect(people.textContent).toContain(queue.appealed);
  });

  // S37-a80: the batches wait in a list of their own, each leading to its sheet.
  it("lists the batches that wait, each with its importer, its lines and its contradictions", async () => {
    lists(
      () => page([]),
      undefined,
      undefined,
      undefined,
      () =>
        json({
          items: [
            batchItem(),
            batchItem({ id: OTHER_ID, contradicted: 0, appealed: true, account_deleted: true }),
          ],
          next_cursor: null,
        }),
    );
    render(<ModerationQueue />);

    const list = await screen.findByRole("list", { name: batches.title });
    const [first, second] = [...list.querySelectorAll<HTMLElement>(":scope > li")];
    const link = within(first!).getByRole("link", { name: batches.batch(4) });
    expect(link.getAttribute("href")).toBe(`/moderation/lot/${BATCH_ID}`);
    expect(first!.textContent).toContain(`@${CONTRIBUTOR}`);
    expect(first!.textContent).toContain(queue.proposedOn("20 décembre 2026"));
    expect(first!.textContent).toContain(batches.contradicted(1));
    expect(first!.textContent).not.toContain(queue.appealed);
    expect(second!.textContent).not.toContain(batches.contradicted(0));
    expect(second!.textContent).toContain(queue.appealed);
    expect(second!.textContent).toContain(queue.accountDeleted);
  });

  // S35b: what an approval of each entry would do, and why the import held it.
  it("lists the entries of the imports that wait, each leading to its own page", async () => {
    lists(
      () => page([]),
      undefined,
      undefined,
      undefined,
      undefined,
      () =>
        json({
          items: [
            importItem(),
            importItem({ id: OTHER_ID, kind: "new_statement", held_for: "refused_before" }),
          ],
          next_cursor: null,
        }),
    );
    render(<ModerationQueue />);

    const list = await screen.findByRole("list", { name: imports.title });
    const [first, second] = within(list).getAllByRole("listitem");
    const link = within(first!).getByRole("link", {
      name: imports.item("correction", "Personne A"),
    });
    expect(link.getAttribute("href")).toBe(`/moderation/import/${IMPORT_ID}`);
    expect(first!.textContent).toContain(imports.heldBy("bot:exemple", "20 décembre 2026"));
    expect(first!.textContent).toContain(imports.heldFor.publisher_unknown);
    expect(first!.textContent).toContain(importItem().text);
    expect(second!.textContent).toContain(imports.item("new_statement", "Personne A"));
    expect(second!.textContent).toContain(imports.heldFor.refused_before);
  });

  it("counts what waits in each section, and leads to the reports and the feedback", async () => {
    const counts = {
      held: 3,
      persons: 1,
      statement_appeals: 2,
      open_reports: 4,
      priority_reports: 1,
      unreviewed_feedback: 5,
      held_imports: 2,
      waiting_replies: 1,
      batches: 2,
    };
    const sent = lists(
      () => page([]),
      undefined,
      undefined,
      () => json(counts),
    );
    render(<ModerationQueue />);

    const waiting = await screen.findByRole("list", { name: summary.title });
    expect(waiting.textContent).toContain(summary.held(3));
    expect(waiting.textContent).toContain(summary.persons(1));
    expect(waiting.textContent).toContain(summary.appeals(2));
    expect(waiting.textContent).toContain(summary.batches(2));
    const reports = within(waiting).getByRole("link", { name: summary.reports(4, 1) });
    expect(reports.getAttribute("href")).toBe("/moderation/signalements");
    const feedback = within(waiting).getByRole("link", { name: summary.feedback(5) });
    expect(feedback.getAttribute("href")).toBe("/moderation/retours");
    expect(waiting.textContent).toContain(summary.imports(2));
    expect(waiting.textContent).toContain(queue.waitingReplies(1));
    expect(sent.filter((request) => request.url.includes(QUEUE)).map((r) => r.url)).toEqual([
      "http://api.test/v1/moderation/queue",
    ]);
  });

  it("leads to the reports and the feedback even when nothing waits; no reply", async () => {
    lists(() => page([]));
    render(<ModerationQueue />);

    const waiting = await screen.findByRole("list", { name: summary.title });
    expect(within(waiting).getByRole("link", { name: summary.reports(0, 0) })).toBeTruthy();
    expect(within(waiting).getByRole("link", { name: summary.feedback(0) })).toBeTruthy();
    expect(waiting.textContent).toContain(summary.imports(0));
    expect(screen.queryByText(queue.waitingReplies(0))).toBeNull();
  });

  it("says when the counts could not be loaded, the lists still shown", async () => {
    lists(
      () => page([]),
      undefined,
      undefined,
      () => problem(500),
    );
    render(<ModerationQueue />);

    expect((await screen.findByRole("alert")).textContent).toBe(summary.error);
    expect(await screen.findByText(queue.empty)).toBeTruthy();
  });

  it("reads the next page when asked, and adds it under the first", async () => {
    const sent = lists((request) =>
      request.url.includes("cursor=")
        ? page([queueItem({ id: OTHER_ID })])
        : json({ items: [queueItem()], next_cursor: "c/2" }),
    );
    render(<ModerationQueue />);

    fireEvent.click(await screen.findByRole("button", { name: queue.more }));

    const list = screen.getByRole("list", { name: queue.title });
    await vi.waitFor(() => expect(list.querySelectorAll(":scope > li")).toHaveLength(2));
    expect(sent.map((request) => request.url).filter((url) => url.includes(HELD))).toEqual([
      "http://api.test/v1/moderation/contributions",
      "http://api.test/v1/moderation/contributions?cursor=c%2F2",
    ]);
  });

  it("says the account is no longer a moderator's when the next page is refused", async () => {
    lists((request) =>
      request.url.includes("cursor=")
        ? problem(403)
        : json({ items: [queueItem()], next_cursor: "c/2" }),
    );
    render(<ModerationQueue />);

    fireEvent.click(await screen.findByRole("button", { name: queue.more }));

    expect(await screen.findByText(moderation.forbidden)).toBeTruthy();
    expect(screen.queryByText(queue.moreError)).toBeNull();
  });

  // S25: the persons a contributor proposed wait in their own list, decided on their own page.
  it("lists the proposed persons, oldest first, each with its Wikidata item", async () => {
    lists(
      () => page([]),
      () =>
        personsPage([
          proposedPerson(),
          proposedPerson({
            id: OTHER_ID,
            account_deleted: true,
            proposed_person: {
              name: "Personne C",
              public_role: "Chercheuse fictive.",
              source_url: "https://labo.example/equipe",
              wikidata_qid: null,
            },
            known: { id: PERSON_ID, name: "Personne A" },
          }),
        ]),
    );
    render(<ModerationQueue />);

    const list = await screen.findByRole("list", { name: persons.title });
    const [first, second] = [...list.querySelectorAll<HTMLElement>(":scope > li")];
    const link = within(first!).getByRole("link", { name: persons.name("Personne B") });
    expect(link.getAttribute("href")).toBe(`/moderation/personne/${PROPOSED_PERSON_ID}`);
    expect(first!.textContent).toContain(`@${CONTRIBUTOR}`);
    expect(first!.textContent).toContain(queue.proposedOn("18 décembre 2026"));
    expect(first!.textContent).toContain("Maire d’une commune fictive.");
    expect(first!.textContent).toContain(persons.qid(PROPOSED_QID));
    expect(within(second!).getByRole("link", { name: persons.name("Personne C") })).toBeTruthy();
    expect(second!.textContent).toContain(persons.noQid);
    expect(second!.textContent).toContain(queue.accountDeleted);
    expect(second!.textContent).toContain(persons.known("Personne A"));
    // The held contributions keep their own list, empty here.
    expect(screen.getByText(queue.empty)).toBeTruthy();
  });

  it("says no person waits, and reads the next page of persons when asked", async () => {
    const sent = lists(
      () => page([]),
      (request) =>
        request.url.includes("cursor=")
          ? personsPage([proposedPerson({ id: OTHER_ID })])
          : personsPage([proposedPerson()], "p/2"),
    );
    render(<ModerationQueue />);

    const list = await screen.findByRole("list", { name: persons.title });
    fireEvent.click(screen.getByRole("button", { name: queue.more }));

    await vi.waitFor(() => expect(list.querySelectorAll(":scope > li")).toHaveLength(2));
    expect(sent.map((request) => request.url).filter((url) => url.includes(PERSONS))).toEqual([
      `http://api.test${PERSONS}`,
      `http://api.test${PERSONS}?cursor=p%2F2`,
    ]);
    expect(screen.queryByRole("button", { name: queue.more })).toBeNull();
  });

  it("says when no person waits for a decision", async () => {
    lists(() => page([queueItem()]));
    render(<ModerationQueue />);

    expect(await screen.findByText(persons.empty)).toBeTruthy();
    expect(screen.queryByRole("list", { name: persons.title })).toBeNull();
  });

  // Next keeps the page, hidden, when the moderator leaves it, and shows the same one again
  // (cacheComponents): the queue is read again, and shows only what waits now.
  it("shows the queue as it is now when the page is shown again", async () => {
    let reads = 0;
    lists(
      () => {
        reads += 1;
        return page(reads === 1 ? [queueItem()] : [queueItem({ id: OTHER_ID, person: null })]);
      },
      () => personsPage(reads === 1 ? [proposedPerson()] : []),
    );
    const shown = (mode: "visible" | "hidden") => (
      <Activity mode={mode}>
        <ModerationQueue />
      </Activity>
    );
    const { rerender } = render(shown("visible"));
    await screen.findByRole("list", { name: persons.title });

    rerender(shown("hidden"));
    rerender(shown("visible"));

    await waitFor(() => expect(screen.queryByRole("list", { name: persons.title })).toBeNull());
    expect(screen.getByText(persons.empty)).toBeTruthy();
    const list = screen.getByRole("list", { name: queue.title });
    const links = within(list).getAllByRole("link");
    expect(links.map((each) => each.getAttribute("href"))).toEqual([
      `/moderation/contribution/${OTHER_ID}`,
    ]);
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

  it("says the account is not a moderator's in place of every list", async () => {
    stubFetch(() => problem(403));
    render(<ModerationQueue />);

    expect(await screen.findByText(moderation.forbidden)).toBeTruthy();
    expect(screen.queryByRole("heading", { name: queue.title })).toBeNull();
  });

  it("says in each list why it cannot be shown", async () => {
    stubFetch(() => problem(503));
    render(<ModerationQueue />);

    await waitFor(() => expect(screen.getAllByText(moderation.unavailable)).toHaveLength(5));
  });

  // S25c (Q7): each list loads and fails on its own; the others still show.
  it("shows the other lists when one cannot be loaded", async () => {
    lists(
      () => problem(503),
      () => personsPage([proposedPerson()]),
      () => problem(500),
    );
    render(<ModerationQueue />);

    expect(await screen.findByRole("list", { name: persons.title })).toBeTruthy();
    const held = screen.getByRole("region", { name: queue.title });
    expect((await within(held).findByRole("alert")).textContent).toBe(moderation.unavailable);
    const appeals = screen.getByRole("region", { name: moderation.appeals.title });
    expect((await within(appeals).findByRole("alert")).textContent).toBe(moderation.appeals.error);
  });

  it("shows the held contributions and the appeals when the persons cannot be loaded", async () => {
    lists(
      () => page([queueItem()]),
      () => problem(500),
      () => appealsPage([statementAppeal()]),
    );
    render(<ModerationQueue />);

    expect(await screen.findByRole("list", { name: queue.title })).toBeTruthy();
    expect(await screen.findByRole("list", { name: moderation.appeals.title })).toBeTruthy();
    const people = screen.getByRole("region", { name: persons.title });
    expect((await within(people).findByRole("alert")).textContent).toBe(persons.error);
  });

  // S25c: the appeals of hidden statements wait in their own list, answered on their own page.
  it("lists the open appeals of hidden statements, oldest first, each linked to its page", async () => {
    const sent = lists(
      () => page([]),
      () => personsPage([]),
      (request) =>
        request.url.includes("cursor=")
          ? appealsPage([statementAppeal({ id: OTHER_ID, person_name: null })])
          : appealsPage([statementAppeal()], "a/2"),
    );
    render(<ModerationQueue />);

    const list = await screen.findByRole("list", { name: moderation.appeals.title });
    const appeals = screen.getByRole("region", { name: moderation.appeals.title });
    fireEvent.click(within(appeals).getByRole("button", { name: queue.more }));
    await vi.waitFor(() => expect(list.querySelectorAll(":scope > li")).toHaveLength(2));
    const [first, second] = [...list.querySelectorAll<HTMLElement>(":scope > li")];
    const link = within(first!).getByRole("link", {
      name: moderation.appeals.statement("Personne A"),
    });
    expect(link.getAttribute("href")).toBe(`/moderation/recours/${APPEAL_ID}`);
    expect(first!.textContent).toContain(moderation.appeals.hiddenOn("19 décembre 2026"));
    expect(first!.textContent).toContain(moderation.appeals.sentOn("20 décembre 2026"));
    expect(first!.textContent).toContain(statementAppeal().statement.text);
    // The words in their own language (review of S25c-1).
    expect(first!.querySelector("blockquote")?.getAttribute("lang")).toBe("fr");
    expect(
      within(second!).getByRole("link", { name: moderation.appeals.statementNoPerson }),
    ).toBeTruthy();
    expect(sent.map((request) => request.url).filter((url) => url.includes(APPEALS))).toEqual([
      `http://api.test${APPEALS}`,
      `http://api.test${APPEALS}?cursor=a%2F2`,
    ]);
  });

  it("says when no appeal waits for an answer", async () => {
    lists(() => page([]));
    render(<ModerationQueue />);

    expect(await screen.findByText(moderation.appeals.empty)).toBeTruthy();
  });
});
