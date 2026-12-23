import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ModerationBatch } from "@/components/moderation-batch";
import { fr } from "@/i18n/fr";
import { codeInWords } from "@/lib/moderation";
import type { BatchSheet } from "@/lib/paroles";
import { forgetSession } from "@/lib/session";
import {
  APPEAL_ID,
  BATCH_ID,
  batchEntry,
  batchLine,
  batchSheet,
  GONE_PERSON,
  LINE_PERSON,
  CONTRIBUTOR,
  DECISION_ID,
  json,
  problem,
} from "../support/fixtures";
import { stubFetch, type Sent } from "../support/fetch";

const { moderation } = fr;
const { batch: texts, item } = moderation;
const BASE = `http://api.test/v1/moderation/batches/${BATCH_ID}`;
const FACTS = "Deux lignes de l’échantillon citent des mots absents de leur page.";
const GROUND = "Règles de contribution : les mots exacts de la personne, à leur source.";
const DECIDED = {
  batch_id: BATCH_ID,
  status: "published",
  decision_id: DECISION_ID,
  statements: 3,
  left_out: 1,
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  forgetSession();
});

interface Answers {
  sheet?: BatchSheet | (() => BatchSheet | Response);
  entries?: (request: Sent) => Response;
  decided?: Response;
}

/** The desk of the batches, as these tests need it. */
function api(answers: Answers = {}): Sent[] {
  return stubFetch((request) => {
    if (request.url.includes("/entries")) {
      return answers.entries?.(request) ?? json({ lines: [], next_after: null });
    }
    if (request.method === "GET") {
      const sheet = answers.sheet ?? batchSheet();
      const found = typeof sheet === "function" ? sheet() : sheet;
      return found instanceof Response ? found : json(found);
    }
    return (answers.decided ?? json(DECIDED)).clone();
  });
}

const posts = (sent: Sent[]) => sent.filter((request) => request.method === "POST");
const sheets = (sent: Sent[]) => sent.filter((request) => request.url === BASE);

function write(facts: string, ground: string): void {
  fireEvent.change(screen.getByRole("textbox", { name: item.facts }), { target: { value: facts } });
  fireEvent.change(screen.getByRole("textbox", { name: item.ground }), {
    target: { value: ground },
  });
}

describe("ModerationBatch", () => {
  // S37-a81: the contradicted lines first, under an alert, each with what its checks found.
  it("puts the contradicted lines of the sample first, under an alert", async () => {
    api();
    render(<ModerationBatch batchId={BATCH_ID} />);

    expect((await screen.findByRole("alert")).textContent).toContain(texts.contradictedAlert);
    expect(screen.getByText(texts.sentBy(CONTRIBUTOR, "20 décembre 2026"))).toBeTruthy();
    expect(screen.getByText(fr.contribution.batch.licences["cc-by-4.0"])).toBeTruthy();
    const sample = screen.getByRole("list", { name: texts.sample });
    const [first, second] = within(sample).getAllByRole("listitem", { name: /Ligne/ });
    expect(first?.textContent).toContain(texts.line(2));
    expect(first?.textContent).toContain(texts.verdicts.contradicted);
    expect(first?.textContent).toContain(batchEntry(2).text);
    expect(first?.textContent).toContain(codeInWords("not_found"));
    expect(second?.textContent).toContain(texts.verdicts.found);
  });

  // Review of S37a: each line names the person it gives the words to; a wrong person is the
  // error a batch must show. A person the site no longer presents: the line is left out.
  it("names the person of each line, or says the site no longer presents them", async () => {
    api({
      entries: () => json({ lines: [batchLine(1, GONE_PERSON), batchLine(2)], next_after: null }),
    });
    render(<ModerationBatch batchId={BATCH_ID} />);

    const sample = await screen.findByRole("list", { name: texts.sample });
    const [first, second] = within(sample).getAllByRole("listitem", { name: /Ligne/ });
    expect(within(first!).getByRole("link", { name: "Personne A" }).getAttribute("href")).toBe(
      `/personne/${LINE_PERSON.id}`,
    );
    expect(first?.textContent).toContain(LINE_PERSON.wikidata_qid);
    expect(second?.textContent).toContain(texts.personGone(GONE_PERSON.wikidata_qid));
    const lines = await screen.findByRole("list", { name: texts.entries });
    await waitFor(() => expect(within(lines).getAllByRole("listitem")).toHaveLength(2));
    expect(lines.textContent).toContain(texts.personGone(GONE_PERSON.wikidata_qid));
    expect(within(lines).getByRole("link", { name: "Personne A" })).toBeTruthy();
  });

  it("reads the lines of the batch page by page", async () => {
    const sent = api({
      entries: (request) =>
        request.url.includes("after=")
          ? json({ lines: [batchLine(3)], next_after: null })
          : json({ lines: [batchLine(1), batchLine(2)], next_after: 2 }),
    });
    render(<ModerationBatch batchId={BATCH_ID} />);

    const lines = await screen.findByRole("list", { name: texts.entries });
    expect(within(lines).getAllByRole("listitem")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: texts.more }));
    await waitFor(() => expect(within(lines).getAllByRole("listitem")).toHaveLength(3));
    expect(screen.queryByRole("button", { name: texts.more })).toBeNull();
    expect(sent.filter((request) => request.url.includes("/entries")).map((r) => r.url)).toEqual([
      `${BASE}/entries`,
      `${BASE}/entries?after=2`,
    ]);
  });

  it("accepts a waiting batch with both reasons, then reads it again", async () => {
    let read = 0;
    const sent = api({
      sheet: () => (read++ === 0 ? batchSheet() : batchSheet({ status: "published" })),
    });
    render(<ModerationBatch batchId={BATCH_ID} />);

    fireEvent.click(await screen.findByRole("button", { name: texts.accept }));
    expect(screen.getByText(item.missingReasons)).toBeTruthy();
    expect(posts(sent)).toEqual([]);
    write(FACTS, GROUND);
    fireEvent.click(screen.getByRole("button", { name: texts.accept }));

    expect(await screen.findByText(texts.accepted(3, 1))).toBeTruthy();
    expect(posts(sent)).toEqual([
      { url: `${BASE}/approval`, method: "POST", body: { facts: FACTS, ground: GROUND } },
    ]);
    await waitFor(() => expect(sheets(sent)).toHaveLength(2));
    expect(await screen.findByRole("button", { name: texts.withdraw })).toBeTruthy();
    expect(screen.queryByRole("button", { name: texts.accept })).toBeNull();
  });

  it("refuses a waiting batch", async () => {
    const sent = api({ decided: json({ ...DECIDED, status: "rejected", statements: 0 }) });
    render(<ModerationBatch batchId={BATCH_ID} />);

    await screen.findByRole("button", { name: texts.refuse });
    write(FACTS, GROUND);
    fireEvent.click(screen.getByRole("button", { name: texts.refuse }));

    expect(await screen.findByText(texts.refused)).toBeTruthy();
    expect(posts(sent).map((request) => request.url)).toEqual([`${BASE}/refusal`]);
  });

  it("shows the appeal of a withdrawal, says the answer is final, and restores or upholds", async () => {
    const sent = api({
      sheet: batchSheet({
        status: "hidden_moderated",
        statements: 3,
        decisions: [
          {
            id: DECISION_ID,
            action: "hide",
            facts: FACTS,
            ground: GROUND,
            attestations: [],
            decided_at: "2026-12-21T09:00:00Z",
          },
        ],
        appeal: {
          id: APPEAL_ID,
          decision_id: DECISION_ID,
          created_at: "2026-12-21T12:00:00Z",
          explanation: "Les lignes contredites ont été corrigées depuis.",
        },
      }),
      decided: json({ ...DECIDED, statements: 3 }),
    });
    render(<ModerationBatch batchId={BATCH_ID} />);

    expect(await screen.findByText(texts.appealAnswer)).toBeTruthy();
    // Review of the S37a fixes: a restore tells the notifiers again; neither reason names one.
    expect(screen.getByText(texts.notifierFactsHint)).toBeTruthy();
    expect(screen.getByText(texts.notifierGroundHint)).toBeTruthy();
    expect(screen.getByRole("button", { name: texts.uphold })).toBeTruthy();
    expect(screen.queryByRole("button", { name: texts.accept })).toBeNull();
    write(FACTS, GROUND);
    fireEvent.click(screen.getByRole("button", { name: texts.restore }));

    expect(await screen.findByText(texts.restored(3))).toBeTruthy();
    expect(posts(sent).map((request) => request.url)).toEqual([`${BASE}/restoration`]);
  });

  it("offers no decision while the sample is checked", async () => {
    api({ sheet: batchSheet({ status: "submitted", sample: [], contradicted: false }) });
    render(<ModerationBatch batchId={BATCH_ID} />);

    expect(await screen.findByText(texts.sampling)).toBeTruthy();
    expect(screen.queryByRole("button", { name: texts.accept })).toBeNull();
    expect(screen.queryByRole("button", { name: texts.refuse })).toBeNull();
  });

  // Review of S37a: a withdrawal closes the open reports on the batch's statements, and its
  // ground goes to their notifiers: the page says so, and says why reasons naming one are refused.
  it("says the reasons of a withdrawal name no notifier, and why they were refused", async () => {
    api({
      sheet: batchSheet({ status: "published" }),
      decided: problem(422, {
        errors: [{ loc: ["body"], msg: "the reasons name who reported", type: "names_a_notifier" }],
      }),
    });
    render(<ModerationBatch batchId={BATCH_ID} />);

    await screen.findByRole("button", { name: texts.withdraw });
    expect(screen.getByText(texts.notifierFactsHint)).toBeTruthy();
    expect(screen.getByText(texts.notifierGroundHint)).toBeTruthy();
    write(FACTS, GROUND);
    fireEvent.click(screen.getByRole("button", { name: texts.withdraw }));

    await waitFor(() =>
      expect(screen.getAllByRole("alert").map((alert) => alert.textContent)).toContain(
        texts.namesANotifier,
      ),
    );
  });

  it("reads the batch again when it changed meanwhile", async () => {
    const sent = api({ decided: problem(409) });
    render(<ModerationBatch batchId={BATCH_ID} />);

    await screen.findByRole("button", { name: texts.refuse });
    write(FACTS, GROUND);
    fireEvent.click(screen.getByRole("button", { name: texts.refuse }));

    expect(await screen.findByText(texts.conflict)).toBeTruthy();
    await waitFor(() => expect(sheets(sent)).toHaveLength(2));
  });

  it("says to sign in again when the session ended", async () => {
    api({ sheet: () => problem(401) });
    render(<ModerationBatch batchId={BATCH_ID} />);

    expect(await screen.findByRole("link", { name: fr.account.nav.signIn })).toBeTruthy();
  });
});
