import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ClaimResult } from "@/components/claim-result";
import { fr } from "@/i18n/fr";
import type { ClaimStreamEvent } from "@/lib/paroles";
import {
  claim,
  conclusion,
  eventStream,
  HYPOTHESIS,
  json,
  onPage,
  passage,
  passageId,
  PERSON,
  PERSON_ID,
  problem,
  QUERY_ID,
  STATS,
} from "../support/fixtures";
import { stubFetch, type Sent } from "../support/fetch";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const SUMMARY = {
  sentences: [{ text: "Un passage soutient la réforme.", passage_ids: [passageId(1)] }],
  reason: null,
  cached: false,
};
const CLASSIFIED: ClaimStreamEvent[] = [
  { event: "passage_classified", data: passage(1, "supports") },
  { event: "passage_classified", data: passage(2, "contradicts") },
  { event: "passage_classified", data: passage(3, "off_topic") },
  { event: "progress", data: { classified: 3, total: 3 } },
];
const ENDING: ClaimStreamEvent[] = [
  { event: "conclusion", data: null },
  { event: "summary", data: SUMMARY },
  {
    event: "done",
    data: {
      stats: { ...STATS, examined: 3 },
      method: {},
      method_version: "0123456789ab",
    },
  },
];

interface Answers {
  stored?: () => Response;
  person?: () => Response;
  stream?: () => Response;
}

function api(answers: Answers = {}): Sent[] {
  return stubFetch((request) => {
    if (request.url.endsWith("/stream")) {
      return (answers.stream ?? (() => eventStream([...CLASSIFIED, ...ENDING])))();
    }
    if (request.url.includes("/v1/persons/")) return (answers.person ?? (() => json(PERSON)))();
    return (answers.stored ?? (() => json(claim())))();
  });
}

function paths(sent: Sent[]): string[] {
  return sent.map((request) => request.url.replace("http://api.test", ""));
}

function column(name: string): HTMLElement {
  return screen.getByRole("region", { name });
}

describe("ClaimResult", () => {
  it("shows the stored search, then streams what is pending", async () => {
    const sent = api();
    render(<ClaimResult queryId={QUERY_ID} />);

    expect(screen.getByRole("status").textContent).toBe(fr.result.loading);
    await waitFor(() =>
      expect(screen.getByRole("status").textContent).toBe(fr.result.progressDone(3)),
    );

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.result.title);
    expect(screen.getByText(onPage(fr.result.hypothesisQuoted(HYPOTHESIS)))).toBeDefined();
    expect(screen.getByText(/Personne A/)).toBeDefined();
    expect(within(column(fr.columns.supports)).getAllByRole("article")).toHaveLength(1);
    expect(within(column(fr.columns.contradicts)).getAllByRole("article")).toHaveLength(1);
    expect(screen.getAllByRole("article")).toHaveLength(2); // the off-topic passage is counted only
    expect(screen.getByText(fr.conclusion.none)).toBeDefined();
    expect(screen.getByText(/Un passage soutient la réforme\./)).toBeDefined();
    expect(screen.getByText(fr.stats.examined(3))).toBeDefined();
    expect(screen.getByText("0123456789ab")).toBeDefined();
    expect(paths(sent).sort()).toEqual(
      [
        `/v1/claims/${QUERY_ID}`,
        `/v1/claims/${QUERY_ID}/stream`,
        `/v1/persons/${PERSON_ID}`,
      ].sort(),
    );
    expect(paths(sent)[0]).toBe(`/v1/claims/${QUERY_ID}`); // the stored result comes first
  });

  // S36
  it("leads to the profile of the person", async () => {
    api();
    render(<ClaimResult queryId={QUERY_ID} />);

    const profile = await screen.findByRole("link", { name: "Personne A" });
    expect(profile.getAttribute("href")).toBe(`/personne/${PERSON_ID}`);
  });

  it("opens no stream for a search with nothing left to do", async () => {
    const stored = claim({
      passages: [passage(1, "supports"), passage(2, "supports"), passage(3, "supports")],
      conclusion: conclusion(3, 0),
      summary: SUMMARY,
      stats: { ...STATS, examined: 3, off_topic: 0 },
    });
    const sent = api({ stored: () => json(stored) });
    render(<ClaimResult queryId={QUERY_ID} />);

    expect(await screen.findByText(onPage("100\u00a0% pour"))).toBeDefined();
    await screen.findByText(/Personne A/);
    expect(paths(sent).some((path) => path.endsWith("/stream"))).toBe(false);
    expect(within(column(fr.columns.contradicts)).getByText(fr.columns.empty)).toBeDefined();
  });

  // S32: the search of a server that writes no summary (ADR-0030) has no summary block at all.
  it("shows no summary block for a search whose method writes none", async () => {
    const stored = claim({
      passages: [passage(1, "supports"), passage(2, "supports"), passage(3, "supports")],
      conclusion: conclusion(3, 0),
      summary: null,
      stats: { ...STATS, examined: 3, off_topic: 0 },
      method: { summary: null },
    });
    const sent = api({ stored: () => json(stored) });
    render(<ClaimResult queryId={QUERY_ID} />);

    expect(await screen.findByText(onPage("100\u00a0% pour"))).toBeDefined();
    await screen.findByText(/Personne A/);
    expect(screen.queryByRole("region", { name: fr.summary.title })).toBeNull();
    expect(screen.queryByText(fr.summary.pending)).toBeNull();
    expect(paths(sent).some((path) => path.endsWith("/stream"))).toBe(false);
  });

  it("shows the pending passages while the stream runs", async () => {
    api({ stream: () => new Response(new ReadableStream(), { status: 200 }) }); // never answers
    render(<ClaimResult queryId={QUERY_ID} />);

    await waitFor(() =>
      expect(screen.getByRole("status").textContent).toBe(fr.result.progress(0, 3)),
    );
    expect(within(column(fr.columns.unclassified)).getAllByRole("article")).toHaveLength(3);
    expect(screen.getByText(fr.conclusion.pending)).toBeDefined();
    expect(screen.getByText(fr.summary.pending)).toBeDefined();
  });

  it("a changed method shows the stored result with a notice", async () => {
    const stored = claim({ passages: [passage(1, "supports"), passage(2, null)] });
    api({ stored: () => json(stored), stream: () => problem(409) });
    render(<ClaimResult queryId={QUERY_ID} />);

    expect((await screen.findByRole("alert")).textContent).toBe(fr.result.methodChanged);
    expect(within(column(fr.columns.supports)).getAllByRole("article")).toHaveLength(1);
    expect(screen.getByText(fr.passage.unclassified.pending)).toBeDefined();
  });

  // S32 review: a search made when the server wrote summaries, read since S32 (409, the method
  // changed): its summary, never stored, will not come. No block says that it will.
  it("a refused stream leaves no summary block waiting for a summary that will not come", async () => {
    const stored = claim({ passages: [passage(1, "supports"), passage(2, "contradicts")] });
    api({ stored: () => json(stored), stream: () => problem(409) });
    render(<ClaimResult queryId={QUERY_ID} />);

    expect((await screen.findByRole("alert")).textContent).toBe(fr.result.methodChanged);
    expect(screen.queryByText(fr.summary.pending)).toBeNull();
    expect(screen.queryByRole("region", { name: fr.summary.title })).toBeNull();
  });

  it("a stream refused for too many searches says when to come back", async () => {
    api({ stream: () => problem(429, { retry_after_s: 600 }) });
    render(<ClaimResult queryId={QUERY_ID} />);

    expect((await screen.findByRole("alert")).textContent).toBe(fr.result.rateLimited(10));
    expect(screen.getAllByRole("article")).toHaveLength(3);
  });

  it("an unknown search says so and offers a new one", async () => {
    const sent = api({ stored: () => problem(404) });
    render(<ClaimResult queryId={QUERY_ID} />);

    expect((await screen.findByRole("alert")).textContent).toBe(fr.result.notFound);
    expect(screen.getByRole("link", { name: fr.result.newSearch }).getAttribute("href")).toBe("/");
    expect(paths(sent)).toEqual([`/v1/claims/${QUERY_ID}`]);
  });

  it("a server without the search says it is unavailable", async () => {
    api({ stored: () => problem(503) });
    render(<ClaimResult queryId={QUERY_ID} />);

    expect((await screen.findByRole("alert")).textContent).toBe(fr.result.unavailable);
  });

  it("an error of the stream keeps what was classified", async () => {
    const failed: ClaimStreamEvent[] = [
      ...CLASSIFIED,
      { event: "error", data: { code: "classifier_refused" } },
    ];
    api({ stream: () => eventStream(failed) });
    render(<ClaimResult queryId={QUERY_ID} />);

    expect((await screen.findByRole("alert")).textContent).toBe(
      fr.result.streamErrors.classifier_refused,
    );
    expect(screen.getAllByRole("article")).toHaveLength(2);
    expect(screen.queryByText(fr.conclusion.pending)).toBeNull();
  });

  it("a stream that ends before its end is reported as a lost connection", async () => {
    api({ stream: () => eventStream(CLASSIFIED) });
    render(<ClaimResult queryId={QUERY_ID} />);

    expect((await screen.findByRole("alert")).textContent).toBe(fr.result.streamErrors.connection);
    expect(screen.getAllByRole("article")).toHaveLength(2);
  });

  it("a person no longer shown does not hide the result", async () => {
    api({ person: () => problem(404) });
    render(<ClaimResult queryId={QUERY_ID} />);

    expect(await screen.findByText(fr.result.personUnknown)).toBeDefined();
    await waitFor(() => expect(screen.getAllByRole("article")).toHaveLength(2));
  });

  it("closes its stream when the page is left", async () => {
    let cancelled = false;
    const body = new ReadableStream<Uint8Array>({ cancel: () => void (cancelled = true) });
    api({ stream: () => new Response(body, { status: 200 }) });
    const { unmount } = render(<ClaimResult queryId={QUERY_ID} />);
    await waitFor(() =>
      expect(screen.getByRole("status").textContent).toBe(fr.result.progress(0, 3)),
    );

    unmount();

    await waitFor(() => expect(cancelled).toBe(true));
  });
});
