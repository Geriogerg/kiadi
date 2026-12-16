// What the result page of a search shows, as its stored result and then its stream arrive
// (roadmap S12). A pure reducer: the page holds no other state of the search.
import type {
  Claim,
  ClaimPassage,
  ClaimStreamEvent,
  Conclusion,
  Stats,
  Summary,
} from "@/lib/paroles";

/** Why the stream stopped before its end; what was classified stays on screen. */
export type StreamError = "classifier_refused" | "internal" | "connection";
/** Why the stream did not run; the stored result is shown instead. */
export type Notice = "method_changed" | "rate_limited" | "unavailable";
/** Why the search itself cannot be shown. */
export type Unreadable = "not_found" | "unavailable" | "network";

export interface ClaimState {
  status: "loading" | "streaming" | "done" | "failed" | "unreadable";
  hypothesis: string | null;
  personId: string | null;
  /** The passages of the search, best first. */
  passages: ClaimPassage[];
  progress: { classified: number; total: number } | null;
  /** `undefined`: not known yet; `null`: too few passages to conclude. */
  conclusion: Conclusion | null | undefined;
  /** `null`: not known yet. */
  summary: Summary | null;
  /** Whether the method of the search writes a summary: without a writer (ADR-0030), none. */
  withSummary: boolean;
  stats: Stats | null;
  methodVersion: string | null;
  streamError: StreamError | null;
  notice: Notice | null;
  retryAfterS: number | null;
  unreadable: Unreadable | null;
  /** The stored result, shown as it is when its stream cannot run. */
  stored: Claim | null;
}

export type ClaimAction =
  | { type: "stored"; result: Claim }
  | { type: "event"; event: ClaimStreamEvent }
  | { type: "refused"; reason: Notice | "connection"; retryAfterS?: number | null }
  | { type: "unreadable"; reason: Unreadable };

export const INITIAL: ClaimState = {
  status: "loading",
  hypothesis: null,
  personId: null,
  passages: [],
  progress: null,
  conclusion: undefined,
  summary: null,
  withSummary: true,
  stats: null,
  methodVersion: null,
  streamError: null,
  notice: null,
  retryAfterS: null,
  unreadable: null,
  stored: null,
};

/** Whether the method of a search names a summary writer (`method.summary`, ADR-0030). */
export function writesSummary(result: Claim): boolean {
  return result.method["summary"] != null;
}

/** Whether the stream has something left to do: a passage to classify, or the summary. */
export function needsStream(result: Claim): boolean {
  const summaryMissing = writesSummary(result) && result.summary === null;
  return summaryMissing || result.passages.some((item) => item.unclassified === "pending");
}

function withPassage(passages: ClaimPassage[], passage: ClaimPassage): ClaimPassage[] {
  const others = passages.filter((item) => item.rank !== passage.rank);
  return [...others, passage].sort((a, b) => a.rank - b.rank);
}

function asStored(state: ClaimState): Pick<ClaimState, "conclusion" | "summary" | "stats"> {
  const stored = state.stored;
  if (stored === null) return { conclusion: null, summary: null, stats: null };
  return { conclusion: stored.conclusion, summary: stored.summary, stats: stored.stats };
}

function afterEvent(state: ClaimState, event: ClaimStreamEvent): ClaimState {
  switch (event.event) {
    case "passage_classified":
      return { ...state, passages: withPassage(state.passages, event.data) };
    case "progress":
      return { ...state, progress: event.data };
    case "conclusion":
      return { ...state, conclusion: event.data };
    case "summary":
      return { ...state, summary: event.data };
    case "done":
      return {
        ...state,
        status: "done",
        stats: event.data.stats,
        methodVersion: event.data.method_version,
      };
    case "error":
      return { ...state, status: "failed", streamError: event.data.code };
  }
}

export function claimReducer(state: ClaimState, action: ClaimAction): ClaimState {
  switch (action.type) {
    case "stored": {
      const result = action.result;
      const base: ClaimState = {
        ...INITIAL,
        hypothesis: result.hypothesis,
        personId: result.person_id,
        passages: [...result.passages].sort((a, b) => a.rank - b.rank),
        methodVersion: result.method_version,
        withSummary: writesSummary(result),
        stored: result,
      };
      if (needsStream(result)) return { ...base, status: "streaming" };
      return {
        ...base,
        status: "done",
        conclusion: result.conclusion,
        summary: result.summary,
        stats: result.stats,
      };
    }
    case "event":
      return afterEvent(state, action.event);
    case "refused":
      if (action.reason === "connection") {
        return { ...state, status: "failed", streamError: "connection" };
      }
      return {
        ...state,
        ...asStored(state),
        status: "done",
        notice: action.reason,
        retryAfterS: action.retryAfterS ?? null,
      };
    case "unreadable":
      return { ...INITIAL, status: "unreadable", unreadable: action.reason };
  }
}

export interface Columns {
  supports: ClaimPassage[];
  contradicts: ClaimPassage[];
  nuanced: ClaimPassage[];
  unclassified: ClaimPassage[];
}

/** Each passage under its label, in the order given; a passage off topic is not shown. */
export function columns(passages: ClaimPassage[]): Columns {
  const shown: Columns = { supports: [], contradicts: [], nuanced: [], unclassified: [] };
  for (const passage of passages) {
    if (passage.label === null) shown.unclassified.push(passage);
    else if (passage.label !== "off_topic") shown[passage.label].push(passage);
  }
  return shown;
}
