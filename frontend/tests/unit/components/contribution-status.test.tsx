import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ContributionPanel, POLL_MS } from "@/components/contribution-panel";
import { fr } from "@/i18n/fr";
import type { Contribution } from "@/lib/paroles";
import { forgetSession } from "@/lib/session";
import {
  BATCH_ID,
  batchContribution,
  contributorDecision,
  CONTRIBUTION_ID,
  DECISION_ID,
  json,
  PAGE_URL,
  PERSON_ID,
  personContribution,
  problem,
  STATEMENT_ID,
  statementContribution,
} from "../support/fixtures";
import { stubFetch, type Sent } from "../support/fetch";

const { contribution } = fr;
const reads = (sent: Sent[]) => sent.filter((request) => request.method === "GET");

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  forgetSession();
});

/** Each read gets the next answer, the last one again once they are used up. */
function api(...answers: (Contribution | Response)[]): Sent[] {
  let last: Contribution | Response | undefined;
  return stubFetch((request) => {
    if (request.method === "POST") return json(statementContribution({ status: "withdrawn" }));
    const answer = answers.shift() ?? last;
    last = answer;
    if (answer === undefined) throw new Error("unexpected request");
    return answer instanceof Response ? answer.clone() : json(answer);
  });
}

/** Let the timers run `ms` and the answers they asked for arrive. */
async function wait(ms: number): Promise<void> {
  await act(() => vi.advanceTimersByTimeAsync(ms));
}

describe("ContributionPanel", () => {
  it("reads the contribution again every 2 s while its checks run, then stops", async () => {
    vi.useFakeTimers();
    const sent = api(
      statementContribution({ status: "submitted" }),
      statementContribution({ status: "auto_checking" }),
      statementContribution({
        status: "awaiting_review",
        checks: [{ kind: "text_match", result: "needs_review", code: "outside_quotation_marks" }],
      }),
    );
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    await wait(0);
    expect(POLL_MS).toBe(2000);
    expect(screen.getByRole("status").textContent).toContain(contribution.statuses.submitted);
    await wait(POLL_MS - 1);
    expect(reads(sent)).toHaveLength(1);
    await wait(1);
    expect(reads(sent)).toHaveLength(2);
    await wait(POLL_MS);
    expect(screen.getByRole("status").textContent).toContain(contribution.statuses.awaiting_review);
    expect(screen.getByText(contribution.checks.codes.outside_quotation_marks)).toBeTruthy();
    await wait(POLL_MS * 3);

    expect(reads(sent).map((request) => request.url)).toEqual(
      Array(3).fill(`http://api.test/v1/contributions/${CONTRIBUTION_ID}`),
    );
  });

  // S37-a78: a batch is read again while its sample is checked, in words of a batch.
  it("reads a batch again while its sample is checked, then stops", async () => {
    vi.useFakeTimers();
    const sent = api(
      batchContribution({ status: "submitted" }),
      batchContribution({ status: "awaiting_review" }),
    );
    render(<ContributionPanel contributionId={BATCH_ID} />);

    await wait(0);
    const { batch } = contribution;
    expect(screen.getByRole("status").textContent).toContain(batch.statuses.submitted);
    expect(screen.getByRole("status").textContent).toContain(batch.statusHelp.submitted);
    await wait(POLL_MS);
    expect(screen.getByRole("status").textContent).toContain(batch.statuses.awaiting_review);
    await wait(POLL_MS * 3);

    expect(reads(sent)).toHaveLength(2);
    expect(screen.queryByRole("list", { name: contribution.panel.checks })).toBeNull();
    expect(screen.getByRole("button", { name: contribution.panel.withdraw })).toBeTruthy();
  });

  it("shows what a batch keeps and, once accepted, what it published", async () => {
    api(
      batchContribution({
        status: "published",
        decided_at: "2026-12-21T10:00:00Z",
        skipped: [7, 9],
        published: 3,
        decision: contributorDecision({ action: "approve" }),
      }),
    );
    render(<ContributionPanel contributionId={BATCH_ID} />);

    const { batch } = contribution;
    expect(await screen.findByText(batch.licences["cc-by-4.0"])).toBeTruthy();
    expect(screen.getByText(batch.entries(4))).toBeTruthy();
    expect(screen.getByText(batch.skipped([7, 9]))).toBeTruthy();
    expect(screen.getByText(batch.published(3, 1))).toBeTruthy();
    expect(screen.getByRole("status").textContent).toContain(batch.statuses.published);
    // Review of S37a: a batch is accepted on its sample, never "published after a reading".
    expect(screen.getByText(batch.decisions.approve)).toBeTruthy();
    expect(screen.queryByText(contribution.panel.decision.actions.approve)).toBeNull();
    expect(screen.queryByRole("button", { name: contribution.panel.withdraw })).toBeNull();
  });

  // Review of S37a: a batch is "to be decided" while it waits only; once decided, its lines are
  // just counted.
  it("says the lines of a batch wait for a decision only while it waits", async () => {
    api(batchContribution({ status: "awaiting_review" }));
    const { unmount } = render(<ContributionPanel contributionId={BATCH_ID} />);
    const { batch } = contribution;
    expect(await screen.findByText(batch.entriesWaiting(4))).toBeTruthy();
    unmount();
    vi.unstubAllGlobals();

    api(batchContribution({ status: "rejected", decided_at: "2026-12-21T10:00:00Z" }));
    render(<ContributionPanel contributionId={BATCH_ID} />);
    expect(await screen.findByText(batch.entries(4))).toBeTruthy();
    expect(screen.queryByText(batch.entriesWaiting(4))).toBeNull();
  });

  // Review of S37a: thousands of lines left out are counted; their numbers stay folded.
  it("counts a long list of lines left out, their numbers folded", async () => {
    const skipped = Array.from({ length: 30 }, (_, at) => at + 1);
    api(batchContribution({ skipped }));
    render(<ContributionPanel contributionId={BATCH_ID} />);

    const { batch } = contribution;
    expect(await screen.findByText(batch.skippedCount(30))).toBeTruthy();
    const folded = screen.getByText(batch.skippedNumbers).closest("details");
    expect(folded?.open).toBe(false);
    expect(folded?.textContent).toContain(skipped.join(", "));
  });

  it("offers to contest the withdrawal of a batch by the moderation", async () => {
    api(
      batchContribution({
        status: "hidden_moderated",
        published: 3,
        decision: contributorDecision({ action: "hide", appealable_until: "2027-06-21" }),
      }),
    );
    render(<ContributionPanel contributionId={BATCH_ID} />);

    expect(await screen.findByRole("status")).toBeTruthy();
    expect(screen.getByRole("status").textContent).toContain(
      contribution.batch.statuses.hidden_moderated,
    );
    expect(screen.getByRole("button", { name: contribution.appeal.send })).toBeTruthy();
  });

  // S37-a64: a statement a batch published is read at its own page, which links its batch.
  it("links a statement a batch published to its batch", async () => {
    api(statementContribution({ status: "published", batch_id: BATCH_ID }));
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    const back = await screen.findByRole("link", { name: contribution.batch.ofBatch });
    expect(back.getAttribute("href")).toBe(`/compte/contributions/${BATCH_ID}`);
  });

  it("says each check in words: what it looked at, what it found, and why", async () => {
    api(
      statementContribution({
        status: "auto_rejected",
        decided_at: "2026-12-18T10:05:00Z",
        checks: [
          { kind: "url_reachable", result: "pass", code: "reachable" },
          { kind: "text_match", result: "fail", code: "not_found" },
          { kind: "publisher_allowlist", result: "pass", code: null },
        ],
      }),
    );
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    const checks = await screen.findByRole("list", { name: contribution.panel.checks });
    const items = [...checks.querySelectorAll("li")].map((item) => item.textContent);
    expect(items).toEqual([
      expect.stringContaining(contribution.checks.kinds.url_reachable),
      expect.stringContaining(contribution.checks.codes.not_found),
      expect.stringContaining(contribution.checks.kinds.publisher_allowlist),
    ]);
    expect(items[0]).toContain(contribution.checks.results.pass);
    expect(items[1]).toContain(contribution.checks.results.fail);
    expect(screen.getByText(contribution.statusHelp.auto_rejected)).toBeTruthy();
  });

  it("shows what was proposed, and links a published proposal to its statement", async () => {
    api(
      statementContribution({
        status: "published",
        statement_id: STATEMENT_ID,
        checks: [{ kind: "text_match", result: "pass", code: "verbatim" }],
      }),
    );
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    const link = await screen.findByRole("link", { name: contribution.panel.published });
    expect(link.getAttribute("href")).toBe(`/parole/${STATEMENT_ID}`);
    expect(screen.getByText(statementContribution().text).getAttribute("lang")).toBe("fr");
    expect(screen.getByRole("link", { name: PAGE_URL }).getAttribute("href")).toBe(PAGE_URL);
    expect(screen.getByRole("link", { name: "Personne A" }).getAttribute("href")).toBe(
      `/personne/${statementContribution().person?.id}`,
    );
    expect(screen.queryByRole("button", { name: contribution.panel.withdraw })).toBeNull();
  });

  it("shows a moderator's refusal: its facts, its ground, that a person took it, and when", async () => {
    api(
      statementContribution({
        status: "rejected",
        decided_at: "2026-12-19T09:00:00Z",
        checks: [{ kind: "text_match", result: "needs_review", code: "outside_quotation_marks" }],
        decision: {
          action: "reject",
          facts: "La page cite ces mots comme ceux d’une autre personne.",
          ground: "Règles de contribution, point 1 : les mots de la personne seulement.",
          decided_at: "2026-12-19T09:00:00Z",
          automated: false,
          id: DECISION_ID,
          appealable_until: null,
          final: false,
        },
      }),
    );
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    const decision = await screen.findByRole("region", { name: contribution.panel.decision.title });
    const text = decision.textContent ?? "";
    expect(text).toContain(contribution.panel.decision.actions.reject);
    expect(text).toContain("La page cite ces mots comme ceux d’une autre personne.");
    expect(text).toContain("Règles de contribution, point 1 : les mots de la personne seulement.");
    expect(text).toContain(contribution.panel.decision.byPerson);
    expect(text).toContain("19 décembre 2026");
    expect(screen.getByText(contribution.statusHelp.rejected)).toBeTruthy();
  });

  it("shows an approval's ground without facts when none were sent", async () => {
    api(
      statementContribution({
        status: "published",
        statement_id: STATEMENT_ID,
        decision: {
          action: "approve",
          facts: null,
          ground: "Règles de contribution, point 2.",
          decided_at: "2026-12-19T09:00:00Z",
          automated: false,
          id: DECISION_ID,
          appealable_until: null,
          final: false,
        },
      }),
    );
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    const decision = await screen.findByRole("region", { name: contribution.panel.decision.title });
    expect(decision.textContent).toContain(contribution.panel.decision.actions.approve);
    expect(decision.textContent).toContain("Règles de contribution, point 2.");
    expect(decision.textContent).not.toContain(contribution.panel.decision.facts);
  });

  it("never says a person took a decision the API marks automatic", async () => {
    api(
      statementContribution({
        status: "rejected",
        decision: {
          action: "reject",
          facts: null,
          ground: "Règles de contribution, point 1.",
          decided_at: "2026-12-19T09:00:00Z",
          automated: true,
          id: DECISION_ID,
          appealable_until: null,
          final: false,
        },
      }),
    );
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    const decision = await screen.findByRole("region", { name: contribution.panel.decision.title });
    expect(decision.textContent).toContain(contribution.panel.decision.automated);
    expect(decision.textContent).not.toContain(contribution.panel.decision.byPerson);
  });

  it("shows no decision block when the checks decided alone", async () => {
    api(statementContribution({ status: "published", statement_id: STATEMENT_ID }));
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    await screen.findByRole("link", { name: contribution.panel.published });
    expect(screen.queryByRole("region", { name: contribution.panel.decision.title })).toBeNull();
  });

  it("offers to withdraw a proposal that waits for a reviewer", async () => {
    const sent = api(statementContribution({ status: "awaiting_review" }));
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    expect(await screen.findByText(contribution.statusHelp.awaiting_review)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: contribution.panel.withdraw }));

    expect(await screen.findByText(contribution.statusHelp.withdrawn)).toBeTruthy();
    expect(sent.filter((request) => request.method === "POST").map((r) => r.url)).toEqual([
      `http://api.test/v1/contributions/${CONTRIBUTION_ID}/withdrawal`,
    ]);
  });

  it("offers to withdraw a proposal only while it waits for its checks", async () => {
    const sent = api(statementContribution({ status: "submitted" }));
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    fireEvent.click(await screen.findByRole("button", { name: contribution.panel.withdraw }));

    expect(await screen.findByText(contribution.statusHelp.withdrawn)).toBeTruthy();
    expect(screen.queryByRole("button", { name: contribution.panel.withdraw })).toBeNull();
    expect(sent.filter((request) => request.method === "POST").map((r) => r.url)).toEqual([
      `http://api.test/v1/contributions/${CONTRIBUTION_ID}/withdrawal`,
    ]);
  });

  it("says when the checks took the proposal before it was withdrawn", async () => {
    stubFetch((request) =>
      request.method === "POST"
        ? problem(409)
        : json(statementContribution({ status: "submitted" })),
    );
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    fireEvent.click(await screen.findByRole("button", { name: contribution.panel.withdraw }));

    expect((await screen.findByRole("alert")).textContent).toBe(contribution.panel.tooLate);
  });

  it("shows a proposed person waiting for a moderator, and reads it once", async () => {
    vi.useFakeTimers();
    const sent = api(personContribution());
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    await wait(0);
    const proposed = personContribution().proposed_person;
    expect(screen.getByRole("status").textContent).toContain(contribution.person.waiting);
    expect(screen.getByText(proposed.name)).toBeTruthy();
    expect(screen.getByText(proposed.public_role)).toBeTruthy();
    expect(screen.getByRole("link", { name: proposed.source_url })).toBeTruthy();
    await wait(POLL_MS * 2);

    expect(reads(sent)).toHaveLength(1);
  });

  // S25: a moderator decides a proposed person; its contributor reads the decision here.
  it("shows an accepted person: the decision, its reasons, and a link to the person's page", async () => {
    api(
      personContribution({
        status: "published",
        decided_at: "2026-12-19T09:00:00Z",
        person: { id: PERSON_ID, name: "Personne B" },
        decision: {
          action: "approve",
          facts: "L’élément Wikidata est celui de la maire que la page montre.",
          ground: "Règles de contribution, point 4.",
          decided_at: "2026-12-19T09:00:00Z",
          automated: false,
          id: DECISION_ID,
          appealable_until: null,
          final: false,
        },
      }),
    );
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    const added = await screen.findByRole("link", { name: contribution.person.seePerson });
    expect(added.getAttribute("href")).toBe(`/personne/${PERSON_ID}`);
    expect(screen.getByRole("status").textContent).toContain(contribution.person.publishedHelp);
    const decision = screen.getByRole("region", { name: contribution.panel.decision.title });
    expect(decision.textContent).toContain("L’élément Wikidata est celui de la maire");
    expect(decision.textContent).toContain(contribution.panel.decision.actions.approve);
  });

  it("shows a refused person's decision, and no page to see", async () => {
    api(
      personContribution({
        status: "rejected",
        decided_at: "2026-12-19T09:00:00Z",
        decision: {
          action: "reject",
          facts: "Aucune page publique ne la montre dans ce rôle.",
          ground: "Règles de contribution, point 4.",
          decided_at: "2026-12-19T09:00:00Z",
          automated: false,
          id: DECISION_ID,
          appealable_until: null,
          final: false,
        },
      }),
    );
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    const decision = await screen.findByRole("region", { name: contribution.panel.decision.title });
    expect(decision.textContent).toContain("Aucune page publique ne la montre dans ce rôle.");
    expect(screen.getByRole("status").textContent).toContain(contribution.person.rejectedHelp);
    expect(screen.queryByRole("link", { name: contribution.person.seePerson })).toBeNull();
  });

  it.each([
    [problem(401), contribution.panel.signedOut],
    [problem(404), contribution.panel.notFound],
    [problem(503), contribution.panel.unavailable],
  ])("says why a contribution cannot be shown (%#)", async (answer, message) => {
    api(answer);
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    expect(await screen.findByText(message)).toBeTruthy();
  });
});
