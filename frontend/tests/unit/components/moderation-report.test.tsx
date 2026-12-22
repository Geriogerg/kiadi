// S25c: a moderator reads one report when they ask to (each reading is recorded), then hides or
// removes the statement it names, or rejects it, once, with both reasons. Invented words,
// fictional persons.
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { Activity } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ModerationReport } from "@/components/moderation-report";
import { fr } from "@/i18n/fr";
import type { ReportFile } from "@/lib/paroles";
import { forgetSession, setSession } from "@/lib/session";
import {
  hideDecision,
  json,
  OTHER_REPORT_ID,
  problem,
  REPORT_ID,
  reportFile,
  STATEMENT_ID,
} from "../support/fixtures";
import { stubFetch, type Sent } from "../support/fetch";

const { moderation } = fr;
const texts = moderation.report;
const ITEM = `http://api.test/v1/moderation/reports/${REPORT_ID}`;
const FACTS = "La vidéo de la séance montre un autre orateur dire ces mots.";
const GROUND = "Règles de contribution, point 2.";
const DECISION = "66666666-6666-4666-8666-666666666666";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  forgetSession();
});

/** The reading gets `file`; a decision gets `decided`. */
function api(file: ReportFile = reportFile(), decided?: Response): Sent[] {
  return stubFetch((request) =>
    request.url.endsWith("/reading")
      ? json(file)
      : (decided?.clone() ??
        json({
          report_id: REPORT_ID,
          decision_id: DECISION,
          action: request.url.endsWith("/rejection") ? "reject_report" : "hide",
          visibility: request.url.endsWith("/rejection") ? null : "hidden_moderated",
        })),
  );
}

async function read(): Promise<void> {
  fireEvent.click(screen.getByRole("button", { name: texts.read }));
  await screen.findByRole("region", { name: texts.sender });
}

function reasons(facts = FACTS, ground = GROUND): void {
  fireEvent.change(screen.getByRole("textbox", { name: moderation.item.facts }), {
    target: { value: facts },
  });
  fireEvent.change(screen.getByRole("textbox", { name: moderation.item.ground }), {
    target: { value: ground },
  });
}

describe("ModerationReport", () => {
  it("reads the report only when asked, then shows its sender, the statement and the others", async () => {
    const sent = api(reportFile({ decisions: [hideDecision({ action: "restore" })] }));
    render(<ModerationReport reportId={REPORT_ID} />);

    expect(screen.getByText(texts.readHint)).toBeTruthy();
    expect(sent).toEqual([]);
    await read();

    expect(sent).toEqual([{ url: `${ITEM}/reading`, method: "POST", body: null }]);
    expect(screen.getByRole("status").textContent).toContain(moderation.reports.statuses.in_review);
    const sender = screen.getByRole("region", { name: texts.sender });
    expect(sender.textContent).toContain(reportFile().explanation);
    expect(sender.textContent).toContain(texts.name("Sacha Exemple"));
    expect(sender.textContent).toContain(texts.address);
    expect(sender.textContent).toContain(fr.report.categories.wrong_attribution);
    const statement = screen.getByRole("region", { name: texts.statement });
    expect(statement.textContent).toContain(moderation.reports.statement("Personne A"));
    expect(statement.querySelector("blockquote")?.getAttribute("lang")).toBe("fr");
    expect(
      within(statement).getByRole("link", { name: texts.seeStatement }).getAttribute("href"),
    ).toBe(`/parole/${STATEMENT_ID}`);
    expect(screen.getByRole("region", { name: moderation.item.decisions }).textContent).toContain(
      moderation.actions.restore,
    );
    const others = screen.getByRole("region", { name: texts.others });
    expect(
      within(others)
        .getByRole("link", { name: fr.report.categories.out_of_context })
        .getAttribute("href"),
    ).toBe(`/moderation/signalement/${OTHER_REPORT_ID}`);
    // Each reason says who reads it, and not to name who reported (D4).
    const facts = screen.getByRole("textbox", { name: moderation.item.facts });
    expect(screen.getByText(texts.factsHint).id).toBe(facts.getAttribute("aria-describedby"));
    const ground = screen.getByRole("textbox", { name: moderation.item.ground });
    expect(screen.getByText(texts.groundHint).id).toBe(ground.getAttribute("aria-describedby"));
  });

  it("shows the passage a passage report names", async () => {
    api(reportFile({ target_type: "passage", passage_text: "Un passage inventé de la séance." }));
    render(<ModerationReport reportId={REPORT_ID} />);
    await read();

    const statement = screen.getByRole("region", { name: texts.statement });
    expect(statement.textContent).toContain(texts.passage);
    expect(statement.textContent).toContain("Un passage inventé de la séance.");
  });

  // Next keeps a page it hides (cacheComponents): shown again, or once the session ends, the
  // notice and who sent it are no longer on screen; reading them again is a new reading.
  it("forgets the notice when the page is hidden, and does not read it again on its own", async () => {
    const sent = api();
    const page = (mode: "visible" | "hidden") => (
      <Activity mode={mode}>
        <ModerationReport reportId={REPORT_ID} />
      </Activity>
    );
    const { rerender } = render(page("visible"));
    await read();

    rerender(page("hidden"));
    rerender(page("visible"));

    expect(await screen.findByRole("button", { name: texts.read })).toBeTruthy();
    expect(screen.queryByText(reportFile().explanation)).toBeNull();
    expect(screen.queryByText(texts.name("Sacha Exemple"))).toBeNull();
    expect(sent).toHaveLength(1);
  });

  it("forgets the notice when the session ends or changes, and offers to read it again", async () => {
    const sent = api();
    act(() => setSession({ handle: "moderation-a", roles: ["moderator"] }));
    render(<ModerationReport reportId={REPORT_ID} />);
    await read();

    // A session check that failed for a moment, then succeeds: the page is not left stuck.
    act(() => setSession(null));
    expect(screen.queryByText(reportFile().explanation)).toBeNull();
    act(() => setSession({ handle: "moderation-a", roles: ["moderator"] }));
    expect(screen.getByRole("button", { name: texts.read })).toBeTruthy();
    await read();

    // Another account signs in on this browser: it does not see the first one's reading.
    act(() => setSession({ handle: "camille-temoin", roles: [] }));
    expect(screen.getByRole("button", { name: texts.read })).toBeTruthy();
    expect(screen.queryByText(reportFile().explanation)).toBeNull();
    expect(screen.queryByText(texts.name("Sacha Exemple"))).toBeNull();
    expect(sent).toHaveLength(2);
  });

  it("says to sign in when a session that has ended refuses the reading or the decision", async () => {
    act(() => setSession({ handle: "moderation-a", roles: ["moderator"] }));
    stubFetch(() => problem(401));
    render(<ModerationReport reportId={REPORT_ID} />);
    fireEvent.click(screen.getByRole("button", { name: texts.read }));
    expect(await screen.findByText(moderation.signedOut)).toBeTruthy();
    cleanup();

    act(() => setSession({ handle: "moderation-a", roles: ["moderator"] }));
    api(reportFile(), problem(401));
    render(<ModerationReport reportId={REPORT_ID} />);
    await read();
    reasons();
    fireEvent.click(screen.getByRole("button", { name: texts.hide }));
    expect(await screen.findByText(moderation.signedOut)).toBeTruthy();
    expect(screen.queryByText(reportFile().explanation)).toBeNull();
  });

  // A reading, or a decision, that answers once the page is hidden does not put the notice back.
  it("drops an answer that comes after the page was hidden", async () => {
    let release: (answer: Response) => void = () => undefined;
    stubFetch(
      () =>
        new Promise<Response>((resolve) => {
          release = resolve;
        }),
    );
    const page = (mode: "visible" | "hidden") => (
      <Activity mode={mode}>
        <ModerationReport reportId={REPORT_ID} />
      </Activity>
    );
    const { rerender } = render(page("visible"));
    fireEvent.click(screen.getByRole("button", { name: texts.read }));
    rerender(page("hidden"));
    await act(async () => {
      release(await json(reportFile()));
    });
    rerender(page("visible"));

    expect(await screen.findByRole("button", { name: texts.read })).toBeTruthy();
    expect(screen.queryByText(reportFile().explanation)).toBeNull();
  });

  it("says when the sender left no name, no address, or one the server cannot read", async () => {
    api(reportFile({ reporter_name: null, has_address: false }));
    render(<ModerationReport reportId={REPORT_ID} />);
    await read();
    const sender = screen.getByRole("region", { name: texts.sender });
    expect(sender.textContent).toContain(texts.anonymous);
    expect(sender.textContent).toContain(texts.noAddress);
    cleanup();

    api(reportFile({ email_unreadable: true }));
    render(<ModerationReport reportId={REPORT_ID} />);
    await read();
    expect(screen.getByRole("region", { name: texts.sender }).textContent).toContain(
      texts.unreadable,
    );
  });

  it("hides the statement with both reasons, once, then says who is told", async () => {
    const sent = api();
    render(<ModerationReport reportId={REPORT_ID} />);
    await read();
    reasons();
    fireEvent.click(screen.getByRole("button", { name: texts.hide }));

    expect(await screen.findByText(texts.hidden)).toBeTruthy();
    expect(screen.queryByRole("button", { name: texts.hide })).toBeNull();
    expect(screen.getByRole("status").textContent).toContain(moderation.reports.statuses.actioned);
    // The hide closed every open report about the statement, and is now among its decisions.
    expect(screen.queryByRole("region", { name: texts.others })).toBeNull();
    const taken = screen.getByRole("region", { name: moderation.item.decisions });
    expect(taken.textContent).toContain(moderation.actions.hide);
    expect(taken.textContent).toContain(FACTS);
    expect(sent.slice(1)).toEqual([
      {
        url: `${ITEM}/action`,
        method: "POST",
        body: { action: "hide", facts: FACTS, ground: GROUND },
      },
    ]);
  });

  it("removes the statement for a legal reason", async () => {
    const sent = api(
      reportFile(),
      json({
        report_id: REPORT_ID,
        decision_id: DECISION,
        action: "remove_legal",
        visibility: "removed_legal",
      }),
    );
    render(<ModerationReport reportId={REPORT_ID} />);
    await read();
    reasons();
    fireEvent.click(screen.getByRole("button", { name: texts.remove }));

    expect(await screen.findByText(texts.removed)).toBeTruthy();
    expect(sent[1]?.body).toEqual({ action: "remove_legal", facts: FACTS, ground: GROUND });
  });

  it("rejects the report: the statement stays visible", async () => {
    const sent = api();
    render(<ModerationReport reportId={REPORT_ID} />);
    await read();
    reasons();
    fireEvent.click(screen.getByRole("button", { name: texts.reject }));

    expect(await screen.findByText(texts.rejected)).toBeTruthy();
    expect(screen.getByRole("status").textContent).toContain(moderation.reports.statuses.rejected);
    // A rejection closes this report only, and is not a decision on the statement.
    expect(screen.getByRole("region", { name: texts.others })).toBeTruthy();
    expect(screen.queryByRole("region", { name: moderation.item.decisions })).toBeNull();
    expect(sent.slice(1)).toEqual([
      { url: `${ITEM}/rejection`, method: "POST", body: { facts: FACTS, ground: GROUND } },
    ]);
  });

  it("asks for both reasons before sending anything", async () => {
    const sent = api();
    render(<ModerationReport reportId={REPORT_ID} />);
    await read();
    reasons(FACTS, " ");
    fireEvent.click(screen.getByRole("button", { name: texts.reject }));

    expect((await screen.findByRole("alert")).textContent).toBe(moderation.item.missingReasons);
    expect(sent).toHaveLength(1);
  });

  it("says reasons that name who reported are refused, and keeps them to be rewritten", async () => {
    api(
      reportFile(),
      problem(422, { errors: [{ type: "names_a_notifier", loc: ["body"], msg: "Refused." }] }),
    );
    render(<ModerationReport reportId={REPORT_ID} />);
    await read();
    reasons("Selon Sacha Exemple, ces mots sont d’un autre.");
    fireEvent.click(screen.getByRole("button", { name: texts.hide }));

    expect((await screen.findByRole("alert")).textContent).toBe(texts.namesANotifier);
    expect(
      (screen.getByRole("textbox", { name: moderation.item.facts }) as HTMLTextAreaElement).value,
    ).toBe("Selon Sacha Exemple, ces mots sont d’un autre.");
  });

  it("says a report another decision closed meanwhile is closed", async () => {
    api(
      reportFile(),
      problem(409, { errors: [{ type: "closed", loc: ["body", "action"], msg: "Closed." }] }),
    );
    render(<ModerationReport reportId={REPORT_ID} />);
    await read();
    reasons();
    fireEvent.click(screen.getByRole("button", { name: texts.reject }));

    // Said by the status line, which a screen reader announces, never "in review" any more.
    await vi.waitFor(() => expect(screen.getByRole("status").textContent).toBe(texts.closed));
    expect(screen.queryByRole("button", { name: texts.reject })).toBeNull();
  });

  it("says a decision's result in a live region that was there before it", async () => {
    api();
    const { container } = render(<ModerationReport reportId={REPORT_ID} />);
    await read();
    const region = container.querySelector('[aria-live="polite"]');
    expect(region?.textContent).toBe("");
    reasons();
    fireEvent.click(screen.getByRole("button", { name: texts.hide }));

    await vi.waitFor(() => expect(region?.textContent).toBe(texts.hidden));
    expect(region?.isConnected).toBe(true);
  });

  it("shows a closed report with its decision, and nothing to decide", async () => {
    api(
      reportFile({ status: "rejected", decision_id: DECISION, decided_at: "2026-12-21T11:00:00Z" }),
    );
    render(<ModerationReport reportId={REPORT_ID} />);
    await read();

    expect(screen.getByRole("status").textContent).toContain(moderation.reports.statuses.rejected);
    expect(screen.queryByRole("region", { name: moderation.item.decide })).toBeNull();
  });

  it("says the statement is no longer known: only a rejection is possible", async () => {
    api(reportFile({ statement: null, person_name: null, other_reports: [] }));
    render(<ModerationReport reportId={REPORT_ID} />);
    await read();

    expect(screen.getByText(texts.unknown)).toBeTruthy();
    expect(screen.queryByRole("button", { name: texts.hide })).toBeNull();
    expect(screen.getByRole("button", { name: texts.reject })).toBeTruthy();
  });

  it("asks a signed-out visitor to sign in, refuses another account, and says a report is gone", async () => {
    for (const [status, shown] of [
      [401, moderation.signedOut],
      [403, moderation.forbidden],
      [404, texts.notFound],
    ] as const) {
      stubFetch(() => problem(status));
      render(<ModerationReport reportId={REPORT_ID} />);
      fireEvent.click(screen.getByRole("button", { name: texts.read }));
      expect(await screen.findByText(shown)).toBeTruthy();
      cleanup();
    }
  });
});
