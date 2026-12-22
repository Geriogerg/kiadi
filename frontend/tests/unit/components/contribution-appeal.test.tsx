// S25c: a contributor contests a moderator's decision from the page of their contribution, once,
// until its last day; the page then follows the appeal. Invented words, fictional persons.
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ContributionPanel } from "@/components/contribution-panel";
import { fr } from "@/i18n/fr";
import type { Contribution } from "@/lib/paroles";
import { forgetSession } from "@/lib/session";
import {
  CONTRIBUTION_ID,
  contributorDecision,
  DECISION_ID,
  json,
  personContribution,
  problem,
  statementContribution,
} from "../support/fixtures";
import { stubFetch, type Sent } from "../support/fetch";

const { contribution } = fr;
const texts = contribution.appeal;
const WHY = "Les mots sont dans l’article, au deuxième paragraphe : relisez la page.";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  forgetSession();
});

const refused = statementContribution({
  status: "rejected",
  decided_at: "2026-12-19T09:00:00Z",
  decision: contributorDecision({ appealable_until: "2027-06-19" }),
});

const reopened = statementContribution({
  status: "awaiting_review",
  decided_at: "2026-12-19T09:00:00Z",
  decision: contributorDecision(),
  appeal: {
    decision_id: DECISION_ID,
    explanation: WHY,
    status: "open",
    created_at: "2026-12-20T08:00:00Z",
    decided_at: null,
  },
});

/** Reads get `shown` (then `after` once an appeal was sent); the appeal gets `answer`. */
function api(shown: Contribution, answer: Response = json(reopened)): Sent[] {
  let appealed = false;
  return stubFetch((request) => {
    if (request.method === "POST") {
      appealed = answer.ok;
      return answer.clone();
    }
    return json(appealed ? reopened : shown);
  });
}

function form(): HTMLElement {
  return screen.getByRole("region", { name: texts.title });
}

describe("ContributionPanel, an appeal", () => {
  it("offers to contest a refusal until its last day, then sends what was written, once", async () => {
    const sent = api(refused);
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    const offered = await screen.findByRole("region", { name: texts.title });
    expect(offered.textContent).toContain(texts.until("19 juin 2027"));
    expect(offered.textContent).toContain(texts.outside);
    const box = within(offered).getByRole("textbox", { name: texts.label });
    fireEvent.change(box, { target: { value: `  ${WHY}  ` } });
    expect(offered.textContent).toContain(texts.counter(WHY.length, 2000));
    fireEvent.click(within(offered).getByRole("button", { name: texts.send }));

    const yours = await screen.findByRole("region", { name: texts.yours.title });
    expect(yours.textContent).toContain(WHY);
    expect(yours.textContent).toContain(texts.yours.statuses.open);
    expect(screen.getByRole("status").textContent).toContain(texts.waiting);
    expect(screen.queryByRole("region", { name: texts.title })).toBeNull();
    expect(screen.queryByRole("button", { name: contribution.panel.withdraw })).toBeNull();
    expect(screen.queryByText(/Décidée le/)).toBeNull();
    expect(sent.filter((request) => request.method === "POST")).toEqual([
      {
        url: `http://api.test/v1/contributions/${CONTRIBUTION_ID}/appeal`,
        method: "POST",
        body: { decision_id: DECISION_ID, explanation: WHY },
      },
    ]);
  });

  it("refuses a blank or too long explanation without sending it", async () => {
    const sent = api(refused);
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);
    await screen.findByRole("region", { name: texts.title });

    fireEvent.click(within(form()).getByRole("button", { name: texts.send }));
    expect((await screen.findByRole("alert")).textContent).toBe(texts.errors.empty);
    fireEvent.change(within(form()).getByRole("textbox", { name: texts.label }), {
      target: { value: "a".repeat(2001) },
    });
    fireEvent.click(within(form()).getByRole("button", { name: texts.send }));
    expect(screen.getByRole("alert").textContent).toBe(texts.errors.tooLong(2000));

    expect(sent.filter((request) => request.method === "POST")).toEqual([]);
  });

  it.each(["changed", "already_appealed", "too_late", "final", "not_appealable"] as const)(
    "says why the appeal was refused (%s) and reads the contribution again",
    async (reason) => {
      const sent = api(
        refused,
        problem(409, { errors: [{ loc: ["body", "decision_id"], msg: reason, type: reason }] }),
      );
      render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);
      await screen.findByRole("region", { name: texts.title });

      fireEvent.change(within(form()).getByRole("textbox", { name: texts.label }), {
        target: { value: WHY },
      });
      fireEvent.click(within(form()).getByRole("button", { name: texts.send }));

      expect((await screen.findByRole("alert")).textContent).toBe(texts.refusals[reason]);
      await vi.waitFor(() =>
        expect(sent.filter((request) => request.method === "GET")).toHaveLength(2),
      );
    },
  );

  it("says a decision that answers the appeal is final, and where else to turn", async () => {
    api(
      statementContribution({
        status: "rejected",
        decision: contributorDecision({ final: true }),
        appeal: {
          decision_id: "77777777-7777-4777-8777-777777777777",
          explanation: WHY,
          status: "upheld",
          created_at: "2026-12-20T08:00:00Z",
          decided_at: "2026-12-21T08:00:00Z",
        },
      }),
    );
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    const decision = await screen.findByRole("region", {
      name: contribution.panel.decision.title,
    });
    expect(decision.textContent).toContain(texts.final);
    expect(
      within(decision).getByRole("link", { name: texts.contactLink }).getAttribute("href"),
    ).toBe("/contact-dsa#contester");
    expect(screen.queryByRole("region", { name: texts.title })).toBeNull();
    const yours = screen.getByRole("region", { name: texts.yours.title });
    expect(yours.textContent).toContain(texts.yours.statuses.upheld);
  });

  it("says an automatic refusal is not contested on the site, and what may be done", async () => {
    api(statementContribution({ status: "auto_rejected", decided_at: "2026-12-18T10:05:00Z" }));
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    expect(await screen.findByText(texts.automatic)).toBeTruthy();
    expect(screen.queryByRole("region", { name: texts.title })).toBeNull();
  });

  // S25c: the statement a contribution published, hidden since by a moderator. The page says
  // so, links to no page that would not show it, and offers to contest the hide.
  it("says a published statement was hidden, without a link to it, and offers to contest", async () => {
    api(
      statementContribution({
        status: "published",
        decided_at: "2026-12-18T10:05:00Z",
        statement_id: null,
        decision: contributorDecision({ action: "hide", appealable_until: "2027-06-19" }),
      }),
    );
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    const status = await screen.findByRole("status");
    expect(status.textContent).toContain(contribution.moderated.hidden);
    expect(status.textContent).toContain(contribution.moderated.help);
    expect(screen.queryByRole("link", { name: contribution.panel.published })).toBeNull();
    const decision = screen.getByRole("region", { name: contribution.panel.decision.title });
    expect(decision.textContent).toContain(contribution.panel.decision.actions.hide);
    expect(form().textContent).toContain(texts.until("19 juin 2027"));
  });

  it("says a statement removed for a legal reason is gone, with no appeal on the site", async () => {
    api(
      statementContribution({
        status: "published",
        decided_at: "2026-12-18T10:05:00Z",
        statement_id: null,
        decision: contributorDecision({ action: "remove_legal" }),
      }),
    );
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    expect((await screen.findByRole("status")).textContent).toContain(
      contribution.moderated.removed,
    );
    expect(screen.queryByRole("region", { name: texts.title })).toBeNull();
    // Contested by writing only, within the same six months the contact page gives.
    const decision = screen.getByRole("region", { name: contribution.panel.decision.title });
    expect(decision.textContent).toMatch(/dans les six mois qui suivent la décision/);
    expect(
      screen
        .getByRole("link", { name: contribution.panel.decision.contestLink })
        .getAttribute("href"),
    ).toBe("/contact-dsa#contester");
  });

  // Review of S25c-2: once its last day has passed, a decision is no longer contested, on the
  // site or by writing (the contact page gives the same six months); only outside redress stays.
  it("says a refusal whose days to appeal have passed is no longer contested", async () => {
    api(
      statementContribution({
        status: "rejected",
        decided_at: "2026-06-18T10:05:00Z",
        decision: contributorDecision({ appealable_until: null }),
      }),
    );
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    const decision = await screen.findByRole("region", {
      name: contribution.panel.decision.title,
    });
    expect(decision.textContent).toContain(contribution.panel.decision.late);
    expect(decision.textContent).not.toContain(contribution.panel.decision.contest);
    expect(screen.queryByRole("region", { name: texts.title })).toBeNull();
  });

  it("shows a hidden statement whose hide is appealed as waiting for the answer", async () => {
    api(
      statementContribution({
        status: "published",
        decided_at: "2026-12-18T10:05:00Z",
        decision: contributorDecision({ action: "hide" }),
        appeal: { ...reopened.appeal!, status: "open" },
      }),
    );
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    expect((await screen.findByRole("status")).textContent).toContain(texts.waiting);
    expect(screen.getByRole("region", { name: texts.yours.title }).textContent).toContain(WHY);
  });

  it("shows a proposed person reopened by its appeal as waiting for the answer", async () => {
    api(
      personContribution({
        status: "submitted",
        decided_at: "2026-12-19T09:00:00Z",
        decision: contributorDecision(),
        appeal: { ...reopened.appeal!, status: "open" },
      }),
    );
    render(<ContributionPanel contributionId={CONTRIBUTION_ID} />);

    expect((await screen.findByRole("status")).textContent).toContain(texts.waiting);
    expect(screen.getByRole("region", { name: texts.yours.title }).textContent).toContain(WHY);
    expect(screen.queryByRole("button", { name: contribution.panel.withdraw })).toBeNull();
  });
});
