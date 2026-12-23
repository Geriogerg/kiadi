// S25c: a moderator reads the appeal of a hidden statement (the statement, what its contributor
// wrote, the decisions taken on it) and answers it once: a restore, or the hide upheld. Invented
// words, fictional persons.
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ModerationStatementAppeal } from "@/components/moderation-appeal";
import { fr } from "@/i18n/fr";
import type { AppealFile } from "@/lib/paroles";
import { forgetSession, useSession } from "@/lib/session";
import {
  APPEAL_ID,
  appealFile,
  BATCH_ID,
  HIDDEN_STATEMENT_ID,
  hideDecision,
  json,
  problem,
} from "../support/fixtures";
import { stubFetch, type Sent } from "../support/fetch";

const { moderation } = fr;
const texts = moderation.statementAppeal;
const ITEM = `http://api.test/v1/moderation/appeals/${APPEAL_ID}`;
const FACTS = "La vidéo de la séance montre la personne dire ces mots.";
const GROUND = "Règles de contribution, point 2.";
const RESTORE_ID = "12121212-1212-4121-8121-121212121212";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  forgetSession();
});

const answered = appealFile({
  status: "reversed",
  decided_at: "2026-12-21T10:00:00Z",
  outcome_id: RESTORE_ID,
  statement: { ...appealFile().statement, visibility: "public" },
  decisions: [
    hideDecision(),
    hideDecision({ id: RESTORE_ID, action: "restore", decided_at: "2026-12-21T10:00:00Z" }),
  ],
});

/** Reads get `shown` (then `after` once an answer was taken); the answer gets `answer`. */
function api(
  shown: AppealFile,
  answer: Response = json({
    appeal_id: APPEAL_ID,
    decision_id: RESTORE_ID,
    action: "restore",
    visibility: "public",
  }),
  after: AppealFile = answered,
): Sent[] {
  let decided = false;
  return stubFetch((request) => {
    if (request.method === "POST") {
      decided = answer.ok;
      return answer.clone();
    }
    return json(decided ? after : shown);
  });
}

function SessionProbe() {
  return <output>{useSession().status}</output>;
}

function reasons(facts = FACTS, ground = GROUND): void {
  fireEvent.change(screen.getByRole("textbox", { name: moderation.item.facts }), {
    target: { value: facts },
  });
  fireEvent.change(screen.getByRole("textbox", { name: moderation.item.ground }), {
    target: { value: ground },
  });
}

describe("ModerationStatementAppeal", () => {
  it("shows the hidden statement, what its contributor wrote and the hide contested", async () => {
    const sent = api(appealFile());
    render(<ModerationStatementAppeal appealId={APPEAL_ID} />);

    expect((await screen.findByRole("status")).textContent).toContain(texts.statuses.open);
    const statement = screen.getByRole("region", { name: texts.statement });
    expect(statement.textContent).toContain(texts.of("Personne A"));
    expect(statement.textContent).toContain(appealFile().statement.text);
    expect(statement.textContent).toContain(moderation.visibilities.hidden_moderated);
    // Hidden: no link to a page that would not show it.
    expect(within(statement).queryByRole("link")).toBeNull();
    const wrote = screen.getByRole("region", { name: texts.explanation });
    expect(wrote.textContent).toContain(appealFile().explanation);
    expect(wrote.textContent).toContain(texts.sentOn("20 décembre 2026"));
    const decisions = screen.getByRole("region", { name: moderation.item.decisions });
    expect(decisions.textContent).toContain(moderation.actions.hide);
    expect(decisions.textContent).toContain(hideDecision().facts);
    expect(screen.getByRole("region", { name: moderation.item.decide }).textContent).toContain(
      texts.answer,
    );
    // Review of S25c-1 (D4): each reason says who reads it, and not to name who reported.
    const facts = screen.getByRole("textbox", { name: moderation.item.facts });
    expect(facts.getAttribute("aria-describedby")).toBeTruthy();
    expect(screen.getByText(texts.factsHint).id).toBe(facts.getAttribute("aria-describedby"));
    const ground = screen.getByRole("textbox", { name: moderation.item.ground });
    expect(screen.getByText(texts.groundHint).id).toBe(ground.getAttribute("aria-describedby"));
    expect(sent).toEqual([{ url: ITEM, method: "GET", body: null }]);
  });

  it("restores the statement with both reasons, once, then shows the appeal answered", async () => {
    const sent = api(appealFile());
    render(<ModerationStatementAppeal appealId={APPEAL_ID} />);
    await screen.findByRole("region", { name: moderation.item.decide });

    reasons();
    fireEvent.click(screen.getByRole("button", { name: texts.reverse }));

    expect(await screen.findByText(texts.reversed)).toBeTruthy();
    expect(screen.getByRole("link", { name: texts.seeStatement }).getAttribute("href")).toBe(
      `/parole/${HIDDEN_STATEMENT_ID}`,
    );
    expect((await screen.findByRole("status")).textContent).toContain(texts.statuses.reversed);
    expect(screen.queryByRole("region", { name: moderation.item.decide })).toBeNull();
    expect(sent.filter((request) => request.method === "POST")).toEqual([
      {
        url: `${ITEM}/decision`,
        method: "POST",
        body: { answer: "reverse", facts: FACTS, ground: GROUND },
      },
    ]);
  });

  it("upholds the hide with both reasons", async () => {
    const upheld = appealFile({
      status: "upheld",
      decided_at: "2026-12-21T10:00:00Z",
      outcome_id: RESTORE_ID,
      decisions: [hideDecision(), hideDecision({ id: RESTORE_ID, action: "uphold" })],
    });
    const sent = api(
      appealFile(),
      json({
        appeal_id: APPEAL_ID,
        decision_id: RESTORE_ID,
        action: "uphold",
        visibility: "hidden_moderated",
      }),
      upheld,
    );
    render(<ModerationStatementAppeal appealId={APPEAL_ID} />);
    await screen.findByRole("region", { name: moderation.item.decide });

    reasons();
    fireEvent.click(screen.getByRole("button", { name: texts.uphold }));

    expect(await screen.findByText(texts.upheld)).toBeTruthy();
    expect(screen.queryByRole("link", { name: texts.seeStatement })).toBeNull();
    expect((await screen.findByRole("status")).textContent).toContain(texts.statuses.upheld);
    expect(sent.find((request) => request.method === "POST")?.body).toEqual({
      answer: "uphold",
      facts: FACTS,
      ground: GROUND,
    });
  });

  it("asks for both reasons before sending anything", async () => {
    const sent = api(appealFile());
    render(<ModerationStatementAppeal appealId={APPEAL_ID} />);
    await screen.findByRole("region", { name: moderation.item.decide });

    reasons(FACTS, "  ");
    fireEvent.click(screen.getByRole("button", { name: texts.reverse }));

    expect((await screen.findByRole("alert")).textContent).toBe(moderation.item.missingReasons);
    expect(sent.filter((request) => request.method === "POST")).toEqual([]);
  });

  it("says reasons that name who reported are refused, and keeps them to be rewritten", async () => {
    api(
      appealFile(),
      problem(422, {
        errors: [{ loc: ["body"], msg: "the reasons name who reported", type: "names_a_notifier" }],
      }),
    );
    render(<ModerationStatementAppeal appealId={APPEAL_ID} />);
    await screen.findByRole("region", { name: moderation.item.decide });

    reasons();
    fireEvent.click(screen.getByRole("button", { name: texts.reverse }));

    expect((await screen.findByRole("alert")).textContent).toBe(texts.namesANotifier);
    expect(
      (screen.getByRole("textbox", { name: moderation.item.facts }) as HTMLTextAreaElement).value,
    ).toBe(FACTS);
  });

  it("says an appeal another answer took is closed, and reads it again", async () => {
    const sent = api(
      appealFile(),
      problem(409, { errors: [{ loc: ["body", "answer"], msg: "closed", type: "closed" }] }),
    );
    render(<ModerationStatementAppeal appealId={APPEAL_ID} />);
    await screen.findByRole("region", { name: moderation.item.decide });

    reasons();
    fireEvent.click(screen.getByRole("button", { name: texts.uphold }));

    expect(await screen.findByText(texts.closed)).toBeTruthy();
    await vi.waitFor(() =>
      expect(sent.filter((request) => request.method === "GET")).toHaveLength(2),
    );
  });

  // Review of S37a: a line of a withdrawn batch is restored with its batch only; the appeal
  // stays open, and the reasons stay to be sent again once the batch is restored.
  it("says a restore waits for the batch when the line's batch is withdrawn", async () => {
    api(
      appealFile(),
      problem(409, {
        errors: [{ loc: ["body", "answer"], msg: "batch_withdrawn", type: "batch_withdrawn" }],
        existing_id: BATCH_ID,
      }),
    );
    render(<ModerationStatementAppeal appealId={APPEAL_ID} />);
    await screen.findByRole("region", { name: moderation.item.decide });

    reasons();
    fireEvent.click(screen.getByRole("button", { name: texts.reverse }));

    expect((await screen.findByRole("alert")).textContent).toContain(texts.batchWithdrawn);
    // Review of the S37a fixes: the page leads to the batch to restore.
    expect(screen.getByRole("link", { name: texts.openBatch }).getAttribute("href")).toBe(
      `/moderation/lot/${BATCH_ID}`,
    );
    expect(screen.queryByText(texts.closed)).toBeNull();
    expect(screen.getByRole("button", { name: texts.uphold })).toBeTruthy();
  });

  it("shows an answered appeal without a way to answer it again", async () => {
    api(answered);
    render(<ModerationStatementAppeal appealId={APPEAL_ID} />);

    expect((await screen.findByRole("status")).textContent).toContain(texts.statuses.reversed);
    expect(screen.queryByRole("region", { name: moderation.item.decide })).toBeNull();
    expect(screen.getByRole("region", { name: texts.statement }).textContent).toContain(
      moderation.visibilities.public,
    );
  });

  it.each([
    [problem(404), texts.notFound],
    [problem(403), moderation.forbidden],
    [problem(503), moderation.unavailable],
    [problem(500), texts.error],
  ])("says why the appeal cannot be shown (%#)", async (answer, message) => {
    stubFetch(() => answer.clone());
    render(<ModerationStatementAppeal appealId={APPEAL_ID} />);

    expect(await screen.findByText(message)).toBeTruthy();
  });

  it("asks to sign in when the session ended, and tells every reader", async () => {
    stubFetch(() => problem(401));
    render(
      <>
        <SessionProbe />
        <ModerationStatementAppeal appealId={APPEAL_ID} />
      </>,
    );

    expect(await screen.findByText(moderation.signedOut)).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("signed-out");
  });
});
