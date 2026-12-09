// Calls to the API, typed by the generated client (src/lib/api, `make gen-api`). Nothing here
// decides anything: the labels, the conclusion and the summary come from the API as they are.
import type { components } from "@/lib/api/schema";
import { API_URL, serverApiUrl } from "@/lib/config";
import { readSse } from "@/lib/sse";

type Schemas = components["schemas"];
export type PersonCard = Schemas["PersonCardOut"];
export type PersonDetail = Schemas["PersonDetailOut"];
export type PersonTopic = Schemas["PersonTopicOut"];
export type Timeline = Schemas["TimelineOut"];
export type TimelineItem = Schemas["TimelineItemOut"];
export type Claim = Schemas["ClaimOut"];
export type ClaimPassage = Schemas["ClaimPassageOut"];
export type ClaimSearch = Schemas["ClaimSearchOut"];
export type ClaimStreamEvent = Schemas["ClaimStreamEvent"];
export type Conclusion = Schemas["ConclusionOut"];
export type Summary = Schemas["SummaryOut"];
export type Stats = Schemas["StatsOut"];
export type StanceLabel = Schemas["StanceLabel"];
export type Statement = Schemas["StatementOut"];
export type StanceFeedback = Schemas["StanceFeedbackIn"];
export type Revision = Schemas["RevisionOut"];
export type Report = Schemas["ReportIn"];
export type ReportCategory = Schemas["ReportCategory"];
export type ReplyRequest = Schemas["ReplyIn"];
export type ReplyCapacity = Schemas["ReplyCapacity"];
export type Reply = Schemas["ReplyOut"];
export type Receipt = Schemas["ReceiptOut"];
export type Methodology = Schemas["MethodologyOut"];
export type Method = Schemas["MethodOut"];
export type Problem = Schemas["Problem"];

/**
 * A request the API refused, or that never reached it (`status` 0). `problem` is the body of
 * the error when the API wrote it.
 */
export class ApiError extends Error {
  readonly status: number;
  readonly problem: Problem | null;

  constructor(status: number, problem: Problem | null = null) {
    super(`API error ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.problem = problem;
  }

  /** Seconds to wait before trying again (429), when the API said so. */
  get retryAfterS(): number | null {
    return this.problem?.retry_after_s ?? null;
  }
}

// Read by name: the DOMException of a test environment is not always the one of `instanceof`.
function isAbort(error: unknown): boolean {
  return typeof error === "object" && error !== null && "name" in error
    ? error.name === "AbortError"
    : false;
}

async function request(path: string, init: RequestInit = {}): Promise<Response> {
  let response: Response;
  try {
    // A page rendered by the server asks the API from the server, not from a browser.
    const base = typeof window === "undefined" ? serverApiUrl() : API_URL;
    response = await fetch(`${base}${path}`, init);
  } catch (error) {
    if (isAbort(error)) throw error;
    throw new ApiError(0);
  }
  if (response.ok) return response;
  let problem: Problem | null = null;
  if (response.headers.get("content-type")?.startsWith("application/problem+json")) {
    problem = (await response.json().catch(() => null)) as Problem | null;
  }
  throw new ApiError(response.status, problem);
}

async function read<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await request(path, signal ? { signal } : {});
  return (await response.json()) as T;
}

function post(path: string, body: unknown): Promise<Response> {
  return request(path, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
}

/** Active persons whose name holds `query` (2 characters at least). */
export async function searchPersons(query: string, signal?: AbortSignal): Promise<PersonCard[]> {
  const found = await read<Schemas["PersonListOut"]>(
    `/v1/persons?${new URLSearchParams({ q: query })}`,
    signal,
  );
  return found.persons;
}

export function getPerson(personId: string, signal?: AbortSignal): Promise<PersonDetail> {
  return read(`/v1/persons/${encodeURIComponent(personId)}`, signal);
}

/** The themes a person talked about, the most present first. */
export async function getPersonTopics(
  personId: string,
  signal?: AbortSignal,
): Promise<PersonTopic[]> {
  const found = await read<Schemas["PersonTopicsOut"]>(
    `/v1/persons/${encodeURIComponent(personId)}/topics`,
    signal,
  );
  return found.topics;
}

/** What narrows a timeline: a theme, a period (days, both included), the cursor of a page. */
export interface TimelineQuery {
  topic?: string | null;
  from?: string | null;
  to?: string | null;
  cursor?: string | null;
}

/** One page of the statements of a person, newest first, those without a date last. */
export function getPersonTimeline(
  personId: string,
  query: TimelineQuery = {},
  signal?: AbortSignal,
): Promise<Timeline> {
  const params = new URLSearchParams();
  for (const name of ["topic", "from", "to", "cursor"] as const) {
    const value = query[name];
    if (value) params.set(name, value);
  }
  const suffix = params.size > 0 ? `?${params}` : "";
  return read(`/v1/persons/${encodeURIComponent(personId)}/timeline${suffix}`, signal);
}

/** Record a search; its passages are then classified by its stream. */
export async function searchClaim(personId: string, hypothesis: string): Promise<ClaimSearch> {
  const body: Schemas["ClaimSearchIn"] = {
    person_id: personId,
    hypothesis,
    filters: { include_unverifiable: false, source_kinds: [], topic_ids: [] },
  };
  return (await (await post("/v1/claims/search", body)).json()) as ClaimSearch;
}

/** The stored result of a search: what its share link shows. Nothing is classified. */
export function getClaim(queryId: string, signal?: AbortSignal): Promise<Claim> {
  return read(`/v1/claims/${encodeURIComponent(queryId)}`, signal);
}

const STREAM_EVENTS: ReadonlySet<string> = new Set<ClaimStreamEvent["event"]>([
  "passage_classified",
  "progress",
  "conclusion",
  "summary",
  "done",
  "error",
]);

/**
 * The events of a search's stream, in order. Throws an `ApiError` when the stream is refused
 * before it starts (404, 409, 429, 503) or cut before its end (status 0). An event of a name
 * this client does not know is skipped.
 */
export async function* streamClaim(
  queryId: string,
  signal?: AbortSignal,
): AsyncGenerator<ClaimStreamEvent> {
  const response = await request(`/v1/claims/${encodeURIComponent(queryId)}/stream`, {
    headers: { accept: "text/event-stream" },
    ...(signal ? { signal } : {}),
  });
  if (response.body === null) return;
  const messages = readSse(response.body, signal);
  for (;;) {
    let next: IteratorResult<{ event: string; data: string }>;
    try {
      next = await messages.next();
    } catch (error) {
      if (isAbort(error)) throw error;
      throw new ApiError(0);
    }
    if (next.done) return;
    const { event, data } = next.value;
    if (STREAM_EVENTS.has(event)) {
      yield { event, data: JSON.parse(data) } as ClaimStreamEvent;
    }
  }
}

export function getStatement(statementId: string, signal?: AbortSignal): Promise<Statement> {
  return read(`/v1/statements/${encodeURIComponent(statementId)}`, signal);
}

/** The versions of a public statement, newest first: who wrote each, why, and what changed. */
export async function getStatementRevisions(
  statementId: string,
  signal?: AbortSignal,
): Promise<Revision[]> {
  const history = await read<Schemas["StatementHistoryOut"]>(
    `/v1/statements/${encodeURIComponent(statementId)}/revisions`,
    signal,
  );
  return history.revisions;
}

/** The search method in use on the server; both fields null when it runs no claim search. */
export function getMethodology(signal?: AbortSignal): Promise<Methodology> {
  return read("/v1/methodology", signal);
}

/** Tell that the label of a passage of a search seems wrong. A blank comment is not sent. */
export async function sendStanceFeedback(feedback: StanceFeedback): Promise<void> {
  const comment = feedback.comment?.trim() || null;
  await post("/v1/stance-feedback", { ...feedback, comment });
}

/**
 * Report a statement or one of its passages. A name or an address left blank is not sent.
 * The receipt holds the reference of the notice, and whether its acknowledgment left.
 */
export async function sendReport(report: Report): Promise<Receipt> {
  const body: Report = {
    ...report,
    reporter_name: report.reporter_name?.trim() || null,
    reporter_email: report.reporter_email?.trim() || null,
  };
  return (await (await post("/v1/reports", body)).json()) as Receipt;
}

/** Ask for a right of reply to a statement. Nothing is published before a moderator read it. */
export async function sendReplyRequest(reply: ReplyRequest): Promise<Receipt> {
  return (await (await post("/v1/replies", reply)).json()) as Receipt;
}
