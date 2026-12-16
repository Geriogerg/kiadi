import { describe, expect, it } from "vitest";
import { claimReducer, columns, INITIAL, needsStream, type ClaimState } from "@/lib/claim-state";
import { claim, conclusion, passage, passageId, STATS } from "../support/fixtures";

function after(...actions: Parameters<typeof claimReducer>[1][]): ClaimState {
  return actions.reduce(claimReducer, INITIAL);
}

const DONE = { stats: STATS, method: {}, method_version: "0123456789ab" };

describe("the state of a search", () => {
  it("a stored result lists its pending passages and waits for its stream", () => {
    const state = after({ type: "stored", result: claim() });

    expect(state.status).toBe("streaming");
    expect(state.passages.map((item) => [item.rank, item.unclassified])).toEqual([
      [1, "pending"],
      [2, "pending"],
      [3, "pending"],
    ]);
    expect([state.conclusion, state.summary, state.stats]).toEqual([undefined, null, null]);
    expect(state.methodVersion).toBe("0123456789ab");
  });

  it("a stored result with nothing left to do is shown as it is", () => {
    const summary = { sentences: [], reason: null, cached: true };
    const result = claim({
      passages: [passage(1, "supports"), passage(2, "contradicts")],
      conclusion: null,
      summary,
      stats: STATS,
    });

    const state = after({ type: "stored", result });

    expect(needsStream(result)).toBe(false);
    expect(state.status).toBe("done");
    expect([state.conclusion, state.summary, state.stats]).toEqual([null, summary, STATS]);
  });

  it("a search needs its stream while a passage is pending or its summary is missing", () => {
    const classified = [passage(1, "supports")];
    const summary = { sentences: [], reason: null, cached: true };

    expect(needsStream(claim({ passages: classified, summary: null }))).toBe(true);
    expect(needsStream(claim({ passages: [passage(1, null)], summary }))).toBe(true);
    expect(needsStream(claim({ passages: classified, summary }))).toBe(false);
  });

  // S32: without a summary writer (ADR-0030), a summary never comes: the stream is not opened
  // for it, and the page shows no summary block.
  it("a search whose method writes no summary needs no stream for it", () => {
    const result = claim({
      passages: [passage(1, "supports")],
      summary: null,
      method: { summary: null },
    });

    const state = after({ type: "stored", result });

    expect(needsStream(result)).toBe(false);
    expect(needsStream({ ...result, passages: [passage(1, null)] })).toBe(true);
    expect(state.status).toBe("done");
    expect(state.withSummary).toBe(false);
    expect(after({ type: "stored", result: claim() }).withSummary).toBe(true);
  });

  it("passages stay in rank order whatever the arrival order", () => {
    const state = after(
      { type: "stored", result: claim() },
      { type: "event", event: { event: "passage_classified", data: passage(3, "contradicts") } },
      { type: "event", event: { event: "passage_classified", data: passage(1, "supports") } },
      { type: "event", event: { event: "passage_classified", data: passage(4, "nuanced") } },
    );

    expect(state.passages.map((item) => [item.rank, item.label])).toEqual([
      [1, "supports"],
      [2, null],
      [3, "contradicts"],
      [4, "nuanced"],
    ]);
  });

  it("a passage sent again replaces the one shown", () => {
    const state = after(
      { type: "event", event: { event: "passage_classified", data: passage(1, "supports") } },
      { type: "event", event: { event: "passage_classified", data: passage(1, "nuanced") } },
    );

    expect(state.passages.map((item) => item.label)).toEqual(["nuanced"]);
  });

  it("follows the stream to its end", () => {
    const summary = { sentences: [], reason: "no_passages" as const, cached: false };
    const streaming = after(
      { type: "stored", result: claim() },
      { type: "event", event: { event: "progress", data: { classified: 5, total: 20 } } },
      { type: "event", event: { event: "conclusion", data: conclusion(2, 1) } },
      { type: "event", event: { event: "summary", data: summary } },
    );
    const done = claimReducer(streaming, { type: "event", event: { event: "done", data: DONE } });

    expect(streaming.progress).toEqual({ classified: 5, total: 20 });
    expect(streaming.conclusion?.share_percent).toBe(67);
    expect(streaming.status).toBe("streaming");
    expect([done.status, done.summary, done.stats]).toEqual(["done", summary, STATS]);
  });

  it("a conclusion event without a conclusion says there is none", () => {
    const state = after(
      { type: "stored", result: claim() },
      { type: "event", event: { event: "conclusion", data: null } },
    );

    expect(state.conclusion).toBeNull();
  });

  it("an error keeps what was classified", () => {
    const state = after(
      { type: "stored", result: claim() },
      { type: "event", event: { event: "passage_classified", data: passage(1, "supports") } },
      { type: "event", event: { event: "error", data: { code: "classifier_refused" } } },
    );

    expect([state.status, state.streamError]).toEqual(["failed", "classifier_refused"]);
    expect(state.passages.map((item) => item.label)).toEqual(["supports", null, null]);
  });

  it("a stream that could not run leaves the stored result on screen", () => {
    const result = claim({ passages: [passage(1, "supports"), passage(2, null)] });
    const changed = after(
      { type: "stored", result },
      { type: "refused", reason: "method_changed" },
    );
    const cut = after({ type: "stored", result }, { type: "refused", reason: "connection" });

    expect([changed.status, changed.notice]).toEqual(["done", "method_changed"]);
    expect(changed.conclusion).toBeNull(); // the stored one
    expect(changed.stats).toEqual(result.stats);
    expect([cut.status, cut.streamError]).toEqual(["failed", "connection"]);
    expect(cut.passages).toHaveLength(2);
  });

  it("a search that cannot be read says why", () => {
    expect(after({ type: "unreadable", reason: "not_found" })).toMatchObject({
      status: "unreadable",
      unreadable: "not_found",
    });
  });
});

describe("columns", () => {
  it("puts each passage under its label and hides those off topic", () => {
    const shown = columns([
      passage(1, "supports"),
      passage(2, "off_topic"),
      passage(3, "contradicts"),
      passage(4, "nuanced"),
      passage(5, null, { unclassified: "budget" }),
      passage(6, "supports"),
    ]);

    expect(shown.supports.map((item) => item.passage_id)).toEqual([passageId(1), passageId(6)]);
    expect(shown.contradicts.map((item) => item.rank)).toEqual([3]);
    expect(shown.nuanced.map((item) => item.rank)).toEqual([4]);
    expect(shown.unclassified.map((item) => item.rank)).toEqual([5]);
  });
});
