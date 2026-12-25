// Calls to the API, typed by the generated client (src/lib/api, `make gen-api`). Nothing here
// decides anything: the labels, the conclusion and the summary come from the API as they are.
import type { components } from "@/lib/api/schema";
import { API_URL, serverApiUrl } from "@/lib/config";
import { readSse } from "@/lib/sse";

type Schemas = components["schemas"];
export type PersonCard = Schemas["PersonCardOut"];
export type PersonDetail = Schemas["PersonDetailOut"];
export type CoveredPerson = Schemas["CoveredPersonOut"];
export type CoveredPersons = Schemas["CoveredPersonsOut"];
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
export type SourceKind = Schemas["SourceKind"];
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
export type SignUp = Schemas["SignUpIn"];
export type LinkSent = Schemas["LinkSentOut"];
export type Session = Schemas["SessionOut"];
export type SignedInAccount = Schemas["AccountOut"];
export type AccountDetails = Schemas["AccountDetailsOut"];
export type StatementProposal = Schemas["ContributionIn"];
export type PersonProposal = Schemas["PersonProposalIn"];
export type StatementContribution = Schemas["StatementContributionOut"];
export type PersonContribution = Schemas["PersonContributionOut"];
export type BatchContribution = Schemas["BatchContributionOut"];
export type Licence = Schemas["Licence"];
export type EntryErrorCode = Schemas["EntryErrorCode"];
export type BatchUpload = Schemas["BatchUploadOut"];
export type Contribution = StatementContribution | PersonContribution | BatchContribution;
export type Contributions = Schemas["ContributionsOut"];
export type ContributionStatus = Schemas["ContributionStatus"];
export type ContributionCheck = Schemas["CheckOut"];
export type CheckKind = Schemas["CheckKind"];
export type CheckResult = Schemas["CheckResult"];
export type PublicCheckCode = Schemas["PublicCheckCode"];
export type ProposalRefusal = Schemas["ProposalRefusal"];
export type ContributorProfile = Schemas["ContributorProfileOut"];
export type ContributedStatement = Schemas["ContributedStatementOut"];
export type ContributorDecision = Schemas["DecisionOut"];
export type ContributionAppeal = Schemas["ContributionAppealOut"];
export type AppealRequest = Schemas["AppealIn"];
export type AppealStatus = Schemas["AppealStatus"];
export type HeldQueue = Schemas["QueueOut"];
export type DeskCounts = Schemas["QueueCountsOut"];
export type HeldItem = Schemas["QueueItemOut"];
export type HeldContribution = Schemas["ReviewItemOut"];
export type ReviewCheck = Schemas["ReviewCheckOut"];
export type ReviewDecision = Schemas["ReviewDecisionOut"];
export type ModerationActionKind = Schemas["ModerationActionKind"];
export type Overlap = Schemas["OverlapOut"];
export type Preview = Schemas["PreviewOut"];
export type Attestation = Schemas["Attestation"];
export type ApprovalRefusal = Schemas["ApprovalRefusal"];
export type Visibility = Schemas["Visibility"];
export type Approval = Schemas["ApprovalIn"];
export type Rejection = Schemas["RejectionIn"];
export type Decided = Schemas["DecidedOut"];
export type ModerationAppeal = Schemas["ModerationAppealOut"];
export type ProposedPersonQueue = Schemas["ProposedPersonsOut"];
export type ProposedPerson = Schemas["ProposedPersonItemOut"];
export type PersonPreview = Schemas["PersonPreviewOut"];
export type WikidataAffiliation = Schemas["WikidataAffiliationOut"];
export type PersonAcceptance = Schemas["AcceptanceIn"];
export type PersonKind = Schemas["PersonKind"];
export type PersonRefusal = Schemas["PersonRefusal"];
export type PersonDecided = Schemas["PersonDecidedOut"];
export type StatementAppeals = Schemas["StatementAppealsOut"];
export type StatementAppeal = Schemas["StatementAppealOut"];
export type AppealFile = Schemas["AppealFileOut"];
export type AppealAnswer = Schemas["AppealAnswerIn"];
export type AppealDecided = Schemas["AppealDecidedOut"];
export type ReportQueue = Schemas["ReportsOut"];
export type ReportItem = Schemas["ReportItemOut"];
export type ReportFile = Schemas["ReportFileOut"];
export type ReportMeasure = Schemas["ReportActionIn"];
export type ReportDecided = Schemas["ReportDecidedOut"];
export type ReportStatus = Schemas["ReportStatus"];
export type FeedbackQueue = Schemas["FeedbackListOut"];
export type FeedbackCase = Schemas["FeedbackOut"];
export type FeedbackOutcome = Schemas["FeedbackOutcome"];
export type FeedbackReviewed = Schemas["FeedbackReviewedOut"];
export type BatchQueue = Schemas["BatchesOut"];
export type BatchItem = Schemas["BatchItemOut"];
export type BatchSheet = Schemas["BatchSheetOut"];
export type SampledLine = Schemas["SampledLineOut"];
export type SampleVerdict = Schemas["SampleVerdict"];
export type BatchEntries = Schemas["BatchEntriesOut"];
export type BatchDecided = Schemas["BatchDecidedOut"];
export type ImportQueue = Schemas["ImportItemsOut"];
export type ImportItem = Schemas["ImportItemOut"];
export type ImportSheet = Schemas["ImportSheetOut"];
export type ImportSide = Schemas["ImportSideOut"];
export type ImportApproval = Schemas["ImportApprovalIn"];
export type ImportDecided = Schemas["ImportDecidedOut"];
export type Compared = Schemas["Compared"];
/** What a moderator decides of a batch (S37): each is a route of its own. */
export type BatchDecision = "approval" | "refusal" | "withdrawal" | "restoration" | "upholding";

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

  /** The person a proposal names again (409), when the API said which one it is. */
  get existingId(): string | null {
    return this.status === 409 ? (this.problem?.existing_id ?? null) : null;
  }

  /** The field a 409 is about (`handle`, `terms_version`), when the API named it. */
  get conflictField(): string | null {
    if (this.status !== 409) return null;
    const field = this.problem?.errors?.[0]?.loc.at(-1);
    return typeof field === "string" ? field : null;
  }
}

// Read by name: the DOMException of a test environment is not always the one of `instanceof`.
function isAbort(error: unknown): boolean {
  return typeof error === "object" && error !== null && "name" in error
    ? error.name === "AbortError"
    : false;
}

/**
 * Whether a call asks for the session cookie (ADR-0032, 8): only the calls of the account do,
 * across origins too ("include"). The others keep the default of fetch ("same-origin"): in
 * development the API is another origin and they send nothing; in production it shares the
 * origin, and its routes that are not the account's never read the cookie. Not "omit": it would
 * also drop the password of the staging (HTTP Basic), and every call of the browser would fail.
 */
type Credentials = "same-origin" | "include";

async function request(
  path: string,
  init: RequestInit = {},
  credentials: Credentials = "same-origin",
): Promise<Response> {
  let response: Response;
  try {
    // A page rendered by the server asks the API from the server, not from a browser.
    const base = typeof window === "undefined" ? serverApiUrl() : API_URL;
    response = await fetch(`${base}${path}`, { ...init, credentials });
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

function post(
  path: string,
  body: unknown,
  credentials: Credentials = "same-origin",
): Promise<Response> {
  return request(
    path,
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    },
    credentials,
  );
}

/** Active persons whose name holds `query` (2 characters at least). */
export async function searchPersons(query: string, signal?: AbortSignal): Promise<PersonCard[]> {
  const found = await read<Schemas["PersonListOut"]>(
    `/v1/persons?${new URLSearchParams({ q: query })}`,
    signal,
  );
  return found.persons;
}

/** The persons a default search finds something of, the most covered first (S36). */
export function getCoveredPersons(options: { limit?: number } = {}): Promise<CoveredPersons> {
  const suffix = options.limit === undefined ? "" : `?limit=${options.limit}`;
  return read(`/v1/persons/covered${suffix}`);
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

/** What widens a search: the contributions that could not be checked (S24), off by default. */
export interface ClaimOptions {
  includeUnverifiable?: boolean;
}

/** Record a search; its passages are then classified by its stream. */
export async function searchClaim(
  personId: string,
  hypothesis: string,
  options: ClaimOptions = {},
): Promise<ClaimSearch> {
  const body: Schemas["ClaimSearchIn"] = {
    person_id: personId,
    hypothesis,
    filters: {
      include_unverifiable: options.includeUnverifiable === true,
      source_kinds: [],
      topic_ids: [],
    },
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

// --- The account (S19, ADR-0032): these calls alone carry the session cookie. ---

/**
 * Ask for the link that creates an account. The answer is the same whatever the address: the
 * link is mailed, or a sign-in link if the address already has an account.
 */
export async function requestSignUp(signUp: SignUp): Promise<LinkSent> {
  return (await (await post("/v1/auth/sign-up", signUp, "include")).json()) as LinkSent;
}

/** Ask for a sign-in link; nothing is mailed to an address without an account. */
export async function requestLoginLink(email: string): Promise<LinkSent> {
  return (await (await post("/v1/auth/login-link", { email }, "include")).json()) as LinkSent;
}

/** Open the link of a mail: the API sets the session cookie. */
export async function openSession(token: string): Promise<Session> {
  return (await (await post("/v1/auth/session", { token }, "include")).json()) as Session;
}

/** Who is signed in: the handle and the roles, or nobody. */
export async function getSession(signal?: AbortSignal): Promise<Session> {
  const response = await request("/v1/auth/session", signal ? { signal } : {}, "include");
  return (await response.json()) as Session;
}

/** Sign out: the session ends on the server and its cookie is cleared. */
export async function logout(): Promise<void> {
  await post("/v1/auth/logout", null, "include");
}

/** The account of the session, with its address. */
export async function getAccount(): Promise<AccountDetails> {
  return (await (await request("/v1/account", {}, "include")).json()) as AccountDetails;
}

/** All the account holds, as the JSON file to save. */
export async function exportAccount(): Promise<Blob> {
  return (await post("/v1/account/export", null, "include")).blob();
}

/** Delete the account, its handle typed again to confirm. */
export async function deleteAccount(handle: string): Promise<void> {
  await post("/v1/account/deletion", { handle }, "include");
}

/** Show or hide the account's public profile (`/contributeur/HANDLE`). */
export async function setPublicProfile(publicProfile: boolean): Promise<void> {
  await post("/v1/account/profile", { public_profile: publicProfile }, "include");
}

/** Accept the CGU the page showed: the version the API asks for before a contribution. */
export async function acceptTerms(termsVersion: string): Promise<void> {
  await post("/v1/account/terms", { terms_version: termsVersion }, "include");
}

// --- The contributions of the account (S24, ADR-0033): they carry the session cookie too. ---

/** Propose a statement: it waits for its checks. */
export async function submitContribution(proposal: StatementProposal): Promise<Contribution> {
  return (await (await post("/v1/contributions", proposal, "include")).json()) as Contribution;
}

/**
 * Send a file of entries under one licence (S37, ADR-0037): its bytes as they are, never read nor
 * decoded by the browser, which would change words (a byte order mark dropped, bad UTF-8 turned
 * into U+FFFD). It becomes a batch that waits for its sample, then for a moderator.
 */
export async function uploadBatch(file: Blob, licence: Licence): Promise<BatchUpload> {
  const response = await request(
    `/v1/imports?${new URLSearchParams({ licence })}`,
    { method: "POST", headers: { "content-type": "application/x-ndjson" }, body: file },
    "include",
  );
  return (await response.json()) as BatchUpload;
}

/** Propose a person the site does not show: it waits for a moderator. */
export async function proposePerson(proposal: PersonProposal): Promise<Contribution> {
  return (await (await post("/v1/persons", proposal, "include")).json()) as Contribution;
}

/** A page of the account's contributions, newest first. */
export async function listContributions(cursor?: string | null): Promise<Contributions> {
  const suffix = cursor ? `?${new URLSearchParams({ cursor })}` : "";
  const response = await request(`/v1/contributions${suffix}`, {}, "include");
  return (await response.json()) as Contributions;
}

/** One contribution of the account, with the checks of its last decision. */
export async function getContribution(
  contributionId: string,
  signal?: AbortSignal,
): Promise<Contribution> {
  const response = await request(
    `/v1/contributions/${encodeURIComponent(contributionId)}`,
    signal ? { signal } : {},
    "include",
  );
  return (await response.json()) as Contribution;
}

/** Withdraw a contribution that still waits. */
export async function withdrawContribution(contributionId: string): Promise<Contribution> {
  const path = `/v1/contributions/${encodeURIComponent(contributionId)}/withdrawal`;
  return (await (await post(path, null, "include")).json()) as Contribution;
}

/**
 * Contest a moderator's decision on a contribution, once (S25c): the decision the page shows and
 * why. A 409 says in a word why it cannot be (`changed`, `already_appealed`, `too_late`, `final`,
 * `not_appealable`).
 */
export async function appealContribution(
  contributionId: string,
  appeal: AppealRequest,
): Promise<Contribution> {
  const path = `/v1/contributions/${encodeURIComponent(contributionId)}/appeal`;
  return (await (await post(path, appeal, "include")).json()) as Contribution;
}

/** A contributor's public profile and a page of their published statements. */
export function getContributor(
  handle: string,
  cursor?: string | null,
  signal?: AbortSignal,
): Promise<ContributorProfile> {
  const suffix = cursor ? `?${new URLSearchParams({ cursor })}` : "";
  return read(`/v1/users/${encodeURIComponent(handle)}${suffix}`, signal);
}

// S25: a moderator decides the held contributions on the site. The routes read the session, so
// the calls ask for the cookie, as the account's do.
const HELD = "/v1/moderation/contributions";

/** A page of the contributions the checks held for a moderator, oldest first. */
/** What waits in each section of the moderators' desk, counted (S25c). */
export async function moderationCounts(): Promise<DeskCounts> {
  return (await (await request("/v1/moderation/queue", {}, "include")).json()) as DeskCounts;
}

export async function listHeldContributions(cursor?: string | null): Promise<HeldQueue> {
  const suffix = cursor ? `?${new URLSearchParams({ cursor })}` : "";
  return (await (await request(`${HELD}${suffix}`, {}, "include")).json()) as HeldQueue;
}

/** A held contribution as a moderator reads it: its checks, overlaps, copy and decisions. */
export async function getHeldContribution(
  contributionId: string,
  signal?: AbortSignal,
): Promise<HeldContribution> {
  const path = `${HELD}/${encodeURIComponent(contributionId)}`;
  const response = await request(path, signal ? { signal } : {}, "include");
  return (await response.json()) as HeldContribution;
}

/** The checks run again on the kept copy, and what an approval would publish. */
export async function previewContribution(contributionId: string): Promise<Preview> {
  const path = `${HELD}/${encodeURIComponent(contributionId)}/preview`;
  return (await (await post(path, null, "include")).json()) as Preview;
}

/** Publish a held contribution, with the words the preview showed. */
export async function approveContribution(
  contributionId: string,
  approval: Approval,
): Promise<Decided> {
  const path = `${HELD}/${encodeURIComponent(contributionId)}/approval`;
  return (await (await post(path, approval, "include")).json()) as Decided;
}

/** Refuse a held contribution; its facts are sent to its contributor. */
export async function rejectContribution(
  contributionId: string,
  rejection: Rejection,
): Promise<Decided> {
  const path = `${HELD}/${encodeURIComponent(contributionId)}/rejection`;
  return (await (await post(path, rejection, "include")).json()) as Decided;
}

// S25: the persons a contributor proposed wait for a moderator, who checks their Wikidata item.
const PROPOSED = "/v1/moderation/persons";

/** A page of the proposed persons that wait for a decision, oldest first. */
export async function listProposedPersons(cursor?: string | null): Promise<ProposedPersonQueue> {
  const suffix = cursor ? `?${new URLSearchParams({ cursor })}` : "";
  const response = await request(`${PROPOSED}${suffix}`, {}, "include");
  return (await response.json()) as ProposedPersonQueue;
}

/** A proposed person as a moderator reads it: the proposal, the person known, the decisions. */
export async function getProposedPerson(
  contributionId: string,
  signal?: AbortSignal,
): Promise<ProposedPerson> {
  const path = `${PROPOSED}/${encodeURIComponent(contributionId)}`;
  const response = await request(path, signal ? { signal } : {}, "include");
  return (await response.json()) as ProposedPerson;
}

/** What Wikidata says of an item, read now: its labels, whether it is a human, who holds it. */
export async function previewPerson(contributionId: string, qid: string): Promise<PersonPreview> {
  const path = `${PROPOSED}/${encodeURIComponent(contributionId)}/preview`;
  return (await (await post(path, { wikidata_qid: qid }, "include")).json()) as PersonPreview;
}

/** Add the proposed person to the site, under one of its Wikidata labels. */
export async function acceptPerson(
  contributionId: string,
  acceptance: PersonAcceptance,
): Promise<PersonDecided> {
  const path = `${PROPOSED}/${encodeURIComponent(contributionId)}/acceptance`;
  return (await (await post(path, acceptance, "include")).json()) as PersonDecided;
}

/** Refuse a proposed person: nothing is written about them; the facts go to the contributor. */
export async function rejectPerson(
  contributionId: string,
  rejection: Rejection,
): Promise<PersonDecided> {
  const path = `${PROPOSED}/${encodeURIComponent(contributionId)}/rejection`;
  return (await (await post(path, rejection, "include")).json()) as PersonDecided;
}

// S25c: the appeals of hidden statements wait on the moderators' desk, each answered once.
const APPEALS = "/v1/moderation/appeals";

/** A page of the open appeals of hidden statements, oldest first. */
export async function listStatementAppeals(cursor?: string | null): Promise<StatementAppeals> {
  const suffix = cursor ? `?${new URLSearchParams({ cursor })}` : "";
  const response = await request(`${APPEALS}${suffix}`, {}, "include");
  return (await response.json()) as StatementAppeals;
}

/** An appeal of a hidden statement: what its contributor wrote, the statement, the decisions. */
export async function getStatementAppeal(
  appealId: string,
  signal?: AbortSignal,
): Promise<AppealFile> {
  const path = `${APPEALS}/${encodeURIComponent(appealId)}`;
  const response = await request(path, signal ? { signal } : {}, "include");
  return (await response.json()) as AppealFile;
}

/** Answer the appeal: restore the statement, or keep it hidden. Final. */
export async function answerStatementAppeal(
  appealId: string,
  answer: AppealAnswer,
): Promise<AppealDecided> {
  const path = `${APPEALS}/${encodeURIComponent(appealId)}/decision`;
  return (await (await post(path, answer, "include")).json()) as AppealDecided;
}

// S25c: the open reports wait on the moderators' desk; each is read, then decided.
const REPORTS = "/v1/moderation/reports";

/** A page of the open reports, priority categories first: never who sent them. */
export async function listReports(cursor?: string | null): Promise<ReportQueue> {
  const suffix = cursor ? `?${new URLSearchParams({ cursor })}` : "";
  const response = await request(`${REPORTS}${suffix}`, {}, "include");
  return (await response.json()) as ReportQueue;
}

/** Read a report with who sent it: a POST, as the API records each reading. */
export async function readReport(reportId: string): Promise<ReportFile> {
  const path = `${REPORTS}/${encodeURIComponent(reportId)}/reading`;
  return (await (await post(path, null, "include")).json()) as ReportFile;
}

/** Hide the statement a report names, or remove it for a legal reason. */
export async function actOnReport(
  reportId: string,
  measure: ReportMeasure,
): Promise<ReportDecided> {
  const path = `${REPORTS}/${encodeURIComponent(reportId)}/action`;
  return (await (await post(path, measure, "include")).json()) as ReportDecided;
}

/** Reject a report: no measure on its statement. */
export async function rejectReport(reportId: string, rejection: Rejection): Promise<ReportDecided> {
  const path = `${REPORTS}/${encodeURIComponent(reportId)}/rejection`;
  return (await (await post(path, rejection, "include")).json()) as ReportDecided;
}

// S37: the batches of entries wait on the moderators' desk, each decided as a whole.
const BATCHES = "/v1/moderation/batches";

/** A page of the batches that wait for a decision, oldest first. */
export async function listBatches(cursor?: string | null): Promise<BatchQueue> {
  const suffix = cursor ? `?${new URLSearchParams({ cursor })}` : "";
  return (await (await request(`${BATCHES}${suffix}`, {}, "include")).json()) as BatchQueue;
}

/** A batch as a moderator reads it: its sample with its checks, its earlier batches, its decisions. */
export async function getBatchSheet(batchId: string, signal?: AbortSignal): Promise<BatchSheet> {
  const path = `${BATCHES}/${encodeURIComponent(batchId)}`;
  return (await (await request(path, signal ? { signal } : {}, "include")).json()) as BatchSheet;
}

/** A page of the lines of a batch, in the order of its file, after the line `after`. */
export async function getBatchEntries(
  batchId: string,
  after?: number | null,
): Promise<BatchEntries> {
  const suffix = after == null ? "" : `?${new URLSearchParams({ after: String(after) })}`;
  const path = `${BATCHES}/${encodeURIComponent(batchId)}/entries${suffix}`;
  return (await (await request(path, {}, "include")).json()) as BatchEntries;
}

/** Decide a batch as a whole, with both reasons; they are sent to its importer. */
export async function decideBatch(
  batchId: string,
  decision: BatchDecision,
  reasons: Rejection,
): Promise<BatchDecided> {
  const path = `${BATCHES}/${encodeURIComponent(batchId)}/${decision}`;
  return (await (await post(path, reasons, "include")).json()) as BatchDecided;
}

// S35b: the entries an import held wait on the moderators' desk, each decided on its own.
const IMPORTS = "/v1/moderation/imports";

/** A page of the entries of the imports that wait for a decision, oldest first. */
export async function listHeldImports(cursor?: string | null): Promise<ImportQueue> {
  const suffix = cursor ? `?${new URLSearchParams({ cursor })}` : "";
  return (await (await request(`${IMPORTS}${suffix}`, {}, "include")).json()) as ImportQueue;
}

/** An entry of an import as a moderator reads it: what is there, and what it says. */
export async function getImportSheet(
  contributionId: string,
  signal?: AbortSignal,
): Promise<ImportSheet> {
  const path = `${IMPORTS}/${encodeURIComponent(contributionId)}`;
  return (await (await request(path, signal ? { signal } : {}, "include")).json()) as ImportSheet;
}

/** Write what the entry says: a 409 if the statement or its source changed since it was read. */
export async function approveImport(
  contributionId: string,
  approval: ImportApproval,
): Promise<ImportDecided> {
  const path = `${IMPORTS}/${encodeURIComponent(contributionId)}/approval`;
  return (await (await post(path, approval, "include")).json()) as ImportDecided;
}

/** Refuse the entry: what is public stays as it is. */
export async function rejectImport(
  contributionId: string,
  rejection: Rejection,
): Promise<ImportDecided> {
  const path = `${IMPORTS}/${encodeURIComponent(contributionId)}/rejection`;
  return (await (await post(path, rejection, "include")).json()) as ImportDecided;
}

const FEEDBACK = "/v1/moderation/feedback";

/**
 * Readers' feedback on stance labels (S25c): the ones no moderator reviewed yet (`outcome`
 * null), or the ones reviewed so, oldest first.
 */
export async function listFeedback(
  outcome: FeedbackOutcome | null,
  cursor?: string | null,
): Promise<FeedbackQueue> {
  const query = new URLSearchParams();
  if (outcome !== null) query.set("outcome", outcome);
  if (cursor) query.set("cursor", cursor);
  const suffix = query.size > 0 ? `?${query}` : "";
  const response = await request(`${FEEDBACK}${suffix}`, {}, "include");
  return (await response.json()) as FeedbackQueue;
}

/** Review a feedback once: kept for the evaluation, or dismissed (its comment is erased). */
export async function reviewFeedback(
  feedbackId: string,
  outcome: FeedbackOutcome,
): Promise<FeedbackReviewed> {
  const path = `${FEEDBACK}/${encodeURIComponent(feedbackId)}/review`;
  return (await (await post(path, { outcome }, "include")).json()) as FeedbackReviewed;
}
