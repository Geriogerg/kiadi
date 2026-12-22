import { afterEach, describe, expect, it, vi } from "vitest";
import {
  acceptTerms,
  ApiError,
  appealContribution,
  approveContribution,
  getHeldContribution,
  listHeldContributions,
  previewContribution,
  rejectContribution,
  acceptPerson,
  actOnReport,
  answerStatementAppeal,
  getProposedPerson,
  getStatementAppeal,
  listProposedPersons,
  listFeedback,
  listReports,
  readReport,
  reviewFeedback,
  rejectReport,
  listStatementAppeals,
  previewPerson,
  rejectPerson,
  setPublicProfile,
  deleteAccount,
  getContribution,
  getContributor,
  listContributions,
  proposePerson,
  submitContribution,
  withdrawContribution,
  exportAccount,
  getAccount,
  getSession,
  logout,
  openSession,
  type Approval,
  type ReplyRequest,
  requestLoginLink,
  requestSignUp,
  getClaim,
  getMethodology,
  getPerson,
  getPersonTimeline,
  getPersonTopics,
  getStatement,
  getStatementRevisions,
  searchClaim,
  searchPersons,
  sendReplyRequest,
  sendReport,
  sendStanceFeedback,
  streamClaim,
} from "@/lib/paroles";
import {
  APPEAL_ID,
  appealFile,
  FEEDBACK_ID,
  feedbackCase,
  REPORT_ID,
  reportFile,
  reportItem,
  claim,
  CONTRIBUTION_ID,
  contributorProfile,
  DECISION_ID,
  eventStream,
  PAGE_URL,
  personContribution,
  personPreview,
  preview,
  PROPOSED_PERSON_ID,
  statementAppeal,
  PROPOSED_QID,
  proposedPerson,
  queueItem,
  reviewItem,
  statementContribution,
  HYPOTHESIS,
  json,
  METHODOLOGY,
  passage,
  passageId,
  PERSON,
  PERSON_ID,
  problem,
  QUERY_ID,
  revision,
  STATEMENT_ID,
  STATS,
  timeline,
  TOPICS,
} from "../support/fixtures";

/** Each request gets the next answer; anything that is not a response is thrown. */
function fetchAnswers(...answers: (Response | Error | DOMException)[]) {
  const mock = vi.fn<typeof fetch>(async () => {
    const answer = answers.shift();
    if (answer === undefined) throw new Error("unexpected request");
    if (!(answer instanceof Response)) throw answer;
    return answer;
  });
  vi.stubGlobal("fetch", mock);
  return mock;
}

async function refusal(promise: Promise<unknown>): Promise<ApiError> {
  try {
    await promise;
  } catch (error) {
    if (error instanceof ApiError) return error;
    throw error;
  }
  throw new Error("the request was not refused");
}

afterEach(() => vi.unstubAllGlobals());

describe("the API calls", () => {
  it("a search returns its id", async () => {
    const answer = {
      query_id: QUERY_ID,
      stream_url: `/v1/claims/${QUERY_ID}/stream`,
      result_url: `/v1/claims/${QUERY_ID}`,
      method_version: "0123456789ab",
    };
    const fetched = fetchAnswers(json(answer, 202));

    const found = await searchClaim(PERSON_ID, HYPOTHESIS);

    expect(found.query_id).toBe(QUERY_ID);
    const [url, init] = fetched.mock.calls[0]!;
    expect(url).toBe("http://api.test/v1/claims/search");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({
      person_id: PERSON_ID,
      hypothesis: HYPOTHESIS,
      filters: { include_unverifiable: false, source_kinds: [], topic_ids: [] },
    });
    expect(new Headers(init?.headers).get("content-type")).toBe("application/json");
  });

  it("a refused search throws its problem, with when to retry", async () => {
    fetchAnswers(problem(429, { retry_after_s: 120 }), problem(404), problem(503));

    const limited = await refusal(searchClaim(PERSON_ID, HYPOTHESIS));
    const gone = await refusal(searchClaim(PERSON_ID, HYPOTHESIS));
    const unavailable = await refusal(searchClaim(PERSON_ID, HYPOTHESIS));

    expect([limited.status, limited.retryAfterS]).toEqual([429, 120]);
    expect([gone.status, gone.retryAfterS]).toEqual([404, null]);
    expect(unavailable.status).toBe(503);
  });

  it("an answer that is not a problem document still throws its status", async () => {
    fetchAnswers(new Response("<html>Bad Gateway</html>", { status: 502 }));

    const refused = await refusal(getClaim(QUERY_ID));

    expect([refused.status, refused.problem]).toEqual([502, null]);
  });

  it("a server that cannot be reached throws status 0", async () => {
    fetchAnswers(new TypeError("Failed to fetch"));

    expect((await refusal(getClaim(QUERY_ID))).status).toBe(0);
  });

  it("an aborted request is not reported as a failure of the API", async () => {
    fetchAnswers(new DOMException("aborted", "AbortError"));

    await expect(getClaim(QUERY_ID)).rejects.toMatchObject({ name: "AbortError" });
  });

  it("persons are searched by an encoded query", async () => {
    const fetched = fetchAnswers(json({ persons: [PERSON] }));

    const found = await searchPersons("Zoé & co");

    expect(found.map((person) => person.display_name)).toEqual(["Personne A"]);
    expect(fetched.mock.calls[0]![0]).toBe("http://api.test/v1/persons?q=Zo%C3%A9+%26+co");
  });

  it("reads a person, a stored search and a statement by id", async () => {
    const fetched = fetchAnswers(json(PERSON), json(claim()), json({ id: "s" }));

    expect((await getPerson(PERSON_ID)).display_name).toBe("Personne A");
    expect((await getClaim(QUERY_ID)).hypothesis).toBe(HYPOTHESIS);
    await getStatement("44444444-4444-4444-8444-444444444444");

    expect(fetched.mock.calls.map(([url]) => url)).toEqual([
      `http://api.test/v1/persons/${PERSON_ID}`,
      `http://api.test/v1/claims/${QUERY_ID}`,
      "http://api.test/v1/statements/44444444-4444-4444-8444-444444444444",
    ]);
  });

  it("reads the themes and the timeline of a person, with its filters", async () => {
    const fetched = fetchAnswers(json({ topics: TOPICS }), json(timeline()), json(timeline()));

    expect(await getPersonTopics(PERSON_ID)).toEqual(TOPICS);
    expect(await getPersonTimeline(PERSON_ID)).toEqual(timeline());
    await getPersonTimeline(PERSON_ID, {
      topic: "retraites",
      from: "2026-01-01",
      to: "2026-03-10",
      cursor: "abc_DEF",
    });

    expect(fetched.mock.calls.map(([url]) => url)).toEqual([
      `http://api.test/v1/persons/${PERSON_ID}/topics`,
      `http://api.test/v1/persons/${PERSON_ID}/timeline`,
      `http://api.test/v1/persons/${PERSON_ID}/timeline?topic=retraites&from=2026-01-01&to=2026-03-10&cursor=abc_DEF`,
    ]);
  });

  it("reads the history of a statement and the method in use", async () => {
    const revisions = [revision(1)];
    const fetched = fetchAnswers(json({ revisions }), json(METHODOLOGY));

    expect(await getStatementRevisions("44444444-4444-4444-8444-444444444444")).toEqual(revisions);
    expect(await getMethodology()).toEqual(METHODOLOGY);
    expect(fetched.mock.calls.map(([url]) => url)).toEqual([
      "http://api.test/v1/statements/44444444-4444-4444-8444-444444444444/revisions",
      "http://api.test/v1/methodology",
    ]);
  });

  it("feedback sends the suggested label and no empty comment", async () => {
    const fetched = fetchAnswers(new Response(null, { status: 204 }));

    await sendStanceFeedback({
      query_id: QUERY_ID,
      passage_id: passage(1, "supports").passage_id,
      suggested_label: "contradicts",
      comment: "  ",
    });

    const [url, init] = fetched.mock.calls[0]!;
    expect(url).toBe("http://api.test/v1/stance-feedback");
    expect(JSON.parse(String(init?.body))).toEqual({
      query_id: QUERY_ID,
      passage_id: passage(1, "supports").passage_id,
      suggested_label: "contradicts",
      comment: null,
    });
  });
});

describe("the requests of a reader", () => {
  const RECEIPT = { reference: "5f0c1e9a-3b6d-4c2e-9a41-7d8e2b1c0f35", acknowledged: true };
  const REPORT = {
    target_type: "passage",
    target_id: passage(1, "supports").passage_id,
    category: "out_of_context",
    explanation: "La phrase répondait à une question que le passage ne montre pas.",
    good_faith: true,
  } as const;
  const REPLY = {
    statement_id: STATEMENT_ID,
    requester_name: "Personne A",
    requester_capacity: "person",
    requester_email: "personne.a@example.org",
    text: "Ce propos répondait à une question précise.",
  } as const;

  it("sends a report and a reply request as the contract types them", async () => {
    const fetched = fetchAnswers(json(RECEIPT, 201), json(RECEIPT, 201), json(RECEIPT, 201));

    const reported = await sendReport({ ...REPORT, reporter_name: "  ", reporter_email: "" });
    await sendReport({
      ...REPORT,
      category: "defamation",
      reporter_name: "Lectrice Exemple",
      reporter_email: "lectrice@example.org",
    });
    const asked = await sendReplyRequest(REPLY);

    expect(reported).toEqual(RECEIPT);
    expect(asked).toEqual(RECEIPT);
    const calls = fetched.mock.calls.map(([url, init]) => [
      url,
      init?.method,
      JSON.parse(String(init?.body)),
    ]);
    expect(calls).toEqual([
      // A name or an address left blank is not sent.
      [
        "http://api.test/v1/reports",
        "POST",
        { ...REPORT, reporter_name: null, reporter_email: null },
      ],
      [
        "http://api.test/v1/reports",
        "POST",
        {
          ...REPORT,
          category: "defamation",
          reporter_name: "Lectrice Exemple",
          reporter_email: "lectrice@example.org",
        },
      ],
      ["http://api.test/v1/replies", "POST", REPLY],
    ]);

    // A refusal is the problem the API wrote, with when to try again.
    fetchAnswers(problem(422), problem(429, { retry_after_s: 1800 }), problem(404), problem(503));
    const invalid = await refusal(sendReport(REPORT));
    const limited = await refusal(sendReport(REPORT));
    const gone = await refusal(sendReplyRequest(REPLY));
    const unavailable = await refusal(sendReplyRequest(REPLY));

    expect(invalid.status).toBe(422);
    expect([limited.status, limited.retryAfterS]).toEqual([429, 1800]);
    expect(gone.status).toBe(404);
    expect(unavailable.status).toBe(503);
  });
});

describe("streamClaim", () => {
  it("yields each event with its data", async () => {
    const fetched = fetchAnswers(
      eventStream([
        { event: "passage_classified", data: passage(1, "supports") },
        { event: "progress", data: { classified: 1, total: 1 } },
        { event: "conclusion", data: null },
        { event: "summary", data: { sentences: [], reason: "no_passages", cached: false } },
        { event: "done", data: { stats: STATS, method: {}, method_version: "0123456789ab" } },
      ]),
    );

    const found = [];
    for await (const event of streamClaim(QUERY_ID)) found.push(event);

    expect(found.map((event) => event.event)).toEqual([
      "passage_classified",
      "progress",
      "conclusion",
      "summary",
      "done",
    ]);
    expect(found[2]).toEqual({ event: "conclusion", data: null });
    expect(found[0]?.event === "passage_classified" && found[0].data.rank).toBe(1);
    const [url, init] = fetched.mock.calls[0]!;
    expect(url).toBe(`http://api.test/v1/claims/${QUERY_ID}/stream`);
    expect(new Headers(init?.headers).get("accept")).toBe("text/event-stream");
  });

  it("a stream refused before it starts throws its problem", async () => {
    fetchAnswers(problem(409));

    const events = streamClaim(QUERY_ID);

    expect((await refusal(events.next())).status).toBe(409);
  });

  it("skips an event it does not know", async () => {
    fetchAnswers(
      new Response('event: later_addition\ndata: {"x":1}\n\nevent: conclusion\ndata: null\n\n', {
        status: 200,
      }),
    );

    const found = [];
    for await (const event of streamClaim(QUERY_ID)) found.push(event.event);

    expect(found).toEqual(["conclusion"]);
  });

  it("a stream cut before its end throws status 0", async () => {
    let pulls = 0;
    const body = new ReadableStream<Uint8Array>({
      pull(controller) {
        pulls += 1;
        if (pulls === 1) {
          controller.enqueue(new TextEncoder().encode("event: conclusion\ndata: null\n\n"));
        } else {
          controller.error(new TypeError("network error"));
        }
      },
    });
    fetchAnswers(new Response(body, { status: 200 }));

    const events = streamClaim(QUERY_ID);

    expect((await events.next()).value).toEqual({ event: "conclusion", data: null });
    expect((await refusal(events.next())).status).toBe(0);
  });
});

// S19 (ADR-0032, 8): the calls of the account ask for the session cookie, even across origins.
// The other calls keep the default of fetch ("same-origin"): in development the API is another
// origin and they send nothing; in production the API shares the origin, and its routes that are
// not the account's never read the cookie. "omit" would also drop the password of the staging
// (HTTP Basic, deploy/Caddyfile): every call of the browser would be refused there.
describe("the session cookie", () => {
  const ACCOUNT = { handle: "camille-temoin", roles: [] };

  function credentialsOf(mock: ReturnType<typeof fetchAnswers>): (string | undefined)[] {
    return mock.mock.calls.map(([, init]) => init?.credentials);
  }

  it("is not asked for by the calls of the site, which keep the default of fetch", async () => {
    const mock = fetchAnswers(
      json({ persons: [] }),
      json(PERSON),
      json({ topics: TOPICS }),
      json(timeline()),
      json({ query_id: QUERY_ID }, 202),
      json(claim()),
      json({ revisions: [revision(1)] }),
      json(METHODOLOGY),
      json(undefined, 201),
      json({ reference: "r", acknowledged: true }, 201),
      json({ reference: "r", acknowledged: true }, 201),
    );

    await searchPersons("Pe");
    await getPerson(PERSON_ID);
    await getPersonTopics(PERSON_ID);
    await getPersonTimeline(PERSON_ID);
    await searchClaim(PERSON_ID, HYPOTHESIS);
    await getClaim(QUERY_ID);
    await getStatementRevisions(STATEMENT_ID);
    await getMethodology();
    await sendStanceFeedback({
      query_id: QUERY_ID,
      passage_id: passageId(1),
      suggested_label: "contradicts",
      comment: null,
    });
    await sendReport({
      target_type: "statement",
      target_id: STATEMENT_ID,
      category: "wrong_attribution",
      explanation: "Une explication fictive assez longue.",
      reporter_name: null,
      reporter_email: null,
      good_faith: true,
    });
    await sendReplyRequest({} as ReplyRequest);

    expect(credentialsOf(mock)).toEqual(Array(11).fill("same-origin"));
  });

  it("is sent by the calls of the account, and only them", async () => {
    const mock = fetchAnswers(
      json({ valid_for_s: 900 }, 202),
      json({ valid_for_s: 900 }, 202),
      json({ account: ACCOUNT }),
      json({ account: ACCOUNT }),
      json({
        handle: "camille-temoin",
        email: "c@example.org",
        created_at: "2026-12-16T10:00:00Z",
        roles: [],
        terms_version: "2026-12-16",
      }),
      new Response('{"format":"paroles.account-export/1"}', {
        status: 200,
        headers: { "content-type": "application/json" },
      }),
      new Response(null, { status: 204 }),
      new Response(null, { status: 204 }),
    );

    expect(
      await requestSignUp({
        email: "c@example.org",
        handle: "camille-temoin",
        terms_version: "2026-12-16",
      }),
    ).toEqual({ valid_for_s: 900 });
    await requestLoginLink("c@example.org");
    expect(await openSession("jeton")).toEqual({ account: ACCOUNT });
    expect(await getSession()).toEqual({ account: ACCOUNT });
    expect((await getAccount()).handle).toBe("camille-temoin");
    const file = await exportAccount();
    await deleteAccount("camille-temoin");
    await logout();

    expect(await file.text()).toBe('{"format":"paroles.account-export/1"}');
    expect(credentialsOf(mock)).toEqual(Array(8).fill("include"));
    expect(mock.mock.calls.map(([url, init]) => `${init?.method ?? "GET"} ${String(url)}`)).toEqual(
      [
        "POST http://api.test/v1/auth/sign-up",
        "POST http://api.test/v1/auth/login-link",
        "POST http://api.test/v1/auth/session",
        "GET http://api.test/v1/auth/session",
        "GET http://api.test/v1/account",
        "POST http://api.test/v1/account/export",
        "POST http://api.test/v1/account/deletion",
        "POST http://api.test/v1/auth/logout",
      ],
    );
  });

  it("the profile setting carries the session cookie and sends the choice", async () => {
    const mock = fetchAnswers(new Response(null, { status: 204 }));

    await setPublicProfile(false);

    expect(credentialsOf(mock)).toEqual(["include"]);
    const [url, init] = mock.mock.calls[0]!;
    expect(`${init?.method} ${String(url)}`).toBe("POST http://api.test/v1/account/profile");
    expect(JSON.parse(String(init?.body))).toEqual({ public_profile: false });
  });

  it("a refused account call throws its problem", async () => {
    fetchAnswers(
      problem(409, { errors: [{ loc: ["body", "handle"], msg: "taken", type: "taken" }] }),
    );

    const refused = await refusal(
      requestSignUp({ email: "c@example.org", handle: "pris", terms_version: "2026-12-16" }),
    );

    expect(refused.status).toBe(409);
    expect(refused.conflictField).toBe("handle");
  });
});

// S24: the contributions are the account's, so their calls ask for the session cookie too; a
// contributor's profile is public, and its call does not.
describe("the calls of the contributions", () => {
  function sentBy(mock: ReturnType<typeof fetchAnswers>) {
    return mock.mock.calls.map(([url, init]) => ({
      request: `${init?.method ?? "GET"} ${String(url)}`,
      credentials: init?.credentials,
      body: typeof init?.body === "string" ? (JSON.parse(init.body) as unknown) : null,
    }));
  }

  it("carry the session cookie, and send what the contract types", async () => {
    const mock = fetchAnswers(
      json(statementContribution(), 201),
      json({ items: [personContribution(), statementContribution()], next_cursor: "c2" }),
      json(statementContribution()),
      json(statementContribution({ status: "withdrawn" })),
      json(personContribution(), 201),
      new Response(null, { status: 204 }),
      json(statementContribution({ status: "awaiting_review" })),
    );
    const proposal = {
      kind: "add_statement",
      version: 1,
      person_id: PERSON_ID,
      text: "Les petites pensions doivent suivre les prix, chaque année.",
      language: "fr",
      spoken_at: "2026-12-01",
      source: { url: PAGE_URL, kind: "press_article" },
      timestamp: null,
    } as const;
    const person = {
      name: "Personne B",
      public_role: "Maire d’une commune fictive.",
      source: { url: "https://commune.example/maire" },
      wikidata_qid: null,
    };

    expect((await submitContribution(proposal)).id).toBe(CONTRIBUTION_ID);
    expect((await listContributions("c/1")).next_cursor).toBe("c2");
    expect((await getContribution(CONTRIBUTION_ID)).status).toBe("submitted");
    expect((await withdrawContribution(CONTRIBUTION_ID)).status).toBe("withdrawn");
    expect((await proposePerson(person)).kind).toBe("add_person");
    await acceptTerms("2026-12-18");
    const appeal = { decision_id: DECISION_ID, explanation: "Relisez la page." };
    expect((await appealContribution(CONTRIBUTION_ID, appeal)).status).toBe("awaiting_review");

    expect(sentBy(mock)).toEqual([
      {
        request: "POST http://api.test/v1/contributions",
        credentials: "include",
        body: proposal,
      },
      {
        request: "GET http://api.test/v1/contributions?cursor=c%2F1",
        credentials: "include",
        body: null,
      },
      {
        request: `GET http://api.test/v1/contributions/${CONTRIBUTION_ID}`,
        credentials: "include",
        body: null,
      },
      {
        request: `POST http://api.test/v1/contributions/${CONTRIBUTION_ID}/withdrawal`,
        credentials: "include",
        body: null,
      },
      { request: "POST http://api.test/v1/persons", credentials: "include", body: person },
      {
        request: "POST http://api.test/v1/account/terms",
        credentials: "include",
        body: { terms_version: "2026-12-18" },
      },
      {
        request: `POST http://api.test/v1/contributions/${CONTRIBUTION_ID}/appeal`,
        credentials: "include",
        body: appeal,
      },
    ]);
  });

  it("list the first page without a cursor", async () => {
    const mock = fetchAnswers(json({ items: [], next_cursor: null }));

    await listContributions();

    expect(sentBy(mock)[0]?.request).toBe("GET http://api.test/v1/contributions");
  });

  it("read a contributor's profile without the cookie, its handle and cursor encoded", async () => {
    const mock = fetchAnswers(json(contributorProfile()), json(contributorProfile()));

    expect((await getContributor("camille-temoin")).handle).toBe("camille-temoin");
    await getContributor("a b", "c/2");

    expect(sentBy(mock).map(({ request, credentials }) => [request, credentials])).toEqual([
      ["GET http://api.test/v1/users/camille-temoin", "same-origin"],
      ["GET http://api.test/v1/users/a%20b?cursor=c%2F2", "same-origin"],
    ]);
  });

  it("a search includes the unverifiable contributions only when asked", async () => {
    const mock = fetchAnswers(json({ query_id: QUERY_ID }, 202), json({ query_id: QUERY_ID }, 202));

    await searchClaim(PERSON_ID, HYPOTHESIS);
    await searchClaim(PERSON_ID, HYPOTHESIS, { includeUnverifiable: true });

    const filters = sentBy(mock).map(
      ({ body }) => (body as { filters: { include_unverifiable: boolean } }).filters,
    );
    expect(filters.map((sent) => sent.include_unverifiable)).toEqual([false, true]);
  });

  it("a known person is refused with its id", async () => {
    fetchAnswers(
      problem(409, {
        errors: [{ loc: ["body", "wikidata_qid"], msg: "known", type: "known" }],
        existing_id: PERSON_ID,
      }),
    );

    const refused = await refusal(
      proposePerson({
        name: "Personne A",
        public_role: "Députée fictive.",
        source: { url: PAGE_URL },
        wikidata_qid: "Q100000001",
      }),
    );

    expect(refused.conflictField).toBe("wikidata_qid");
    expect(refused.existingId).toBe(PERSON_ID);
  });
});

// S25: the moderation routes read the session of a moderator, so their calls ask for the cookie.
describe("the calls of the moderation", () => {
  function sentBy(mock: ReturnType<typeof fetchAnswers>) {
    return mock.mock.calls.map(([url, init]) => ({
      request: `${init?.method ?? "GET"} ${String(url)}`,
      credentials: init?.credentials,
      body: typeof init?.body === "string" ? (JSON.parse(init.body) as unknown) : null,
    }));
  }
  const decided = {
    contribution_id: CONTRIBUTION_ID,
    status: "published",
    statement_id: STATEMENT_ID,
    decision_id: "66666666-6666-4666-8666-666666666666",
  };

  it("carry the session cookie, and send what the contract types", async () => {
    const mock = fetchAnswers(
      json({ items: [queueItem()], next_cursor: "c2", held_imports: 0, waiting_replies: 1 }),
      json({ items: [], next_cursor: null, held_imports: 0, waiting_replies: 0 }),
      json(reviewItem()),
      json(preview()),
      json(decided),
      json({ ...decided, status: "rejected", statement_id: null }),
    );
    const approval: Approval = {
      facts: "Les mots sont ceux de la personne, lus sur la page.",
      ground: "Les règles de contribution, point 2.",
      expected_text: "Les petites pensions doivent suivre les prix, chaque année.",
      attestations: ["persons_words"],
    };
    const rejection = { facts: "La page ne cite pas ces mots.", ground: "Les règles, point 1." };

    expect((await listHeldContributions()).next_cursor).toBe("c2");
    await listHeldContributions("c/2");
    expect((await getHeldContribution(CONTRIBUTION_ID)).status).toBe("awaiting_review");
    expect((await previewContribution(CONTRIBUTION_ID)).basis.needs).toEqual(["persons_words"]);
    expect((await approveContribution(CONTRIBUTION_ID, approval)).status).toBe("published");
    expect((await rejectContribution(CONTRIBUTION_ID, rejection)).status).toBe("rejected");

    const base = `http://api.test/v1/moderation/contributions`;
    expect(sentBy(mock)).toEqual([
      { request: `GET ${base}`, credentials: "include", body: null },
      { request: `GET ${base}?cursor=c%2F2`, credentials: "include", body: null },
      { request: `GET ${base}/${CONTRIBUTION_ID}`, credentials: "include", body: null },
      { request: `POST ${base}/${CONTRIBUTION_ID}/preview`, credentials: "include", body: null },
      {
        request: `POST ${base}/${CONTRIBUTION_ID}/approval`,
        credentials: "include",
        body: approval,
      },
      {
        request: `POST ${base}/${CONTRIBUTION_ID}/rejection`,
        credentials: "include",
        body: rejection,
      },
    ]);
  });

  it("on proposed persons carry the session cookie, and send what the contract types", async () => {
    const decidedPerson = {
      contribution_id: PROPOSED_PERSON_ID,
      status: "published",
      person_id: PERSON_ID,
      decision_id: "66666666-6666-4666-8666-666666666666",
    };
    const mock = fetchAnswers(
      json({ items: [proposedPerson()], next_cursor: "c2" }),
      json({ items: [], next_cursor: null }),
      json(proposedPerson()),
      json(personPreview()),
      json(decidedPerson),
      json({ ...decidedPerson, status: "rejected", person_id: null }),
    );
    const acceptance = {
      facts: "L’élément Wikidata est celui d’une maire, nommée ainsi sur la page.",
      ground: "Les règles de contribution, point 4.",
      wikidata_qid: PROPOSED_QID,
      display_name: "Personne B",
      kind: "politician",
      an_actor_ref: null,
    } as const;
    const rejection = { facts: "Aucune source ne la montre.", ground: "Les règles, point 4." };

    expect((await listProposedPersons()).next_cursor).toBe("c2");
    await listProposedPersons("c/2");
    expect((await getProposedPerson(PROPOSED_PERSON_ID)).status).toBe("submitted");
    expect((await previewPerson(PROPOSED_PERSON_ID, PROPOSED_QID)).human).toBe(true);
    expect((await acceptPerson(PROPOSED_PERSON_ID, acceptance)).person_id).toBe(PERSON_ID);
    expect((await rejectPerson(PROPOSED_PERSON_ID, rejection)).status).toBe("rejected");

    const base = `http://api.test/v1/moderation/persons`;
    const item = `${base}/${PROPOSED_PERSON_ID}`;
    expect(sentBy(mock)).toEqual([
      { request: `GET ${base}`, credentials: "include", body: null },
      { request: `GET ${base}?cursor=c%2F2`, credentials: "include", body: null },
      { request: `GET ${item}`, credentials: "include", body: null },
      {
        request: `POST ${item}/preview`,
        credentials: "include",
        body: { wikidata_qid: PROPOSED_QID },
      },
      { request: `POST ${item}/acceptance`, credentials: "include", body: acceptance },
      { request: `POST ${item}/rejection`, credentials: "include", body: rejection },
    ]);
  });

  it("on appeals of hidden statements carry the session cookie (S25c)", async () => {
    const decided = {
      appeal_id: APPEAL_ID,
      decision_id: "66666666-6666-4666-8666-666666666666",
      action: "restore",
      visibility: "public",
    };
    const mock = fetchAnswers(
      json({ items: [statementAppeal()], next_cursor: "a2" }),
      json({ items: [], next_cursor: null }),
      json(appealFile()),
      json(decided),
    );
    const answer = {
      answer: "reverse",
      facts: "La vidéo de la séance montre la personne dire ces mots.",
      ground: "Les règles de contribution, point 2.",
    } as const;

    expect((await listStatementAppeals()).next_cursor).toBe("a2");
    await listStatementAppeals("a/2");
    expect((await getStatementAppeal(APPEAL_ID)).status).toBe("open");
    expect((await answerStatementAppeal(APPEAL_ID, answer)).visibility).toBe("public");

    const base = `http://api.test/v1/moderation/appeals`;
    expect(sentBy(mock)).toEqual([
      { request: `GET ${base}`, credentials: "include", body: null },
      { request: `GET ${base}?cursor=a%2F2`, credentials: "include", body: null },
      { request: `GET ${base}/${APPEAL_ID}`, credentials: "include", body: null },
      { request: `POST ${base}/${APPEAL_ID}/decision`, credentials: "include", body: answer },
    ]);
  });

  it("on reports carry the session cookie, and a reading is a POST (S25c)", async () => {
    const decided = {
      report_id: REPORT_ID,
      decision_id: "66666666-6666-4666-8666-666666666666",
      action: "hide",
      visibility: "hidden_moderated",
    };
    const mock = fetchAnswers(
      json({ items: [reportItem()], next_cursor: "r2" }),
      json({ items: [], next_cursor: null }),
      json(reportFile()),
      json(decided),
      json({ ...decided, action: "reject_report", visibility: null }),
    );
    const reasons = {
      facts: "La vidéo de la séance montre un autre orateur.",
      ground: "Les règles de contribution, point 2.",
    };
    const measure = { action: "hide", ...reasons } as const;

    expect((await listReports()).next_cursor).toBe("r2");
    await listReports("r/2");
    expect((await readReport(REPORT_ID)).reporter_name).toBe("Sacha Exemple");
    expect((await actOnReport(REPORT_ID, measure)).visibility).toBe("hidden_moderated");
    expect((await rejectReport(REPORT_ID, reasons)).action).toBe("reject_report");

    const base = `http://api.test/v1/moderation/reports`;
    expect(sentBy(mock)).toEqual([
      { request: `GET ${base}`, credentials: "include", body: null },
      { request: `GET ${base}?cursor=r%2F2`, credentials: "include", body: null },
      { request: `POST ${base}/${REPORT_ID}/reading`, credentials: "include", body: null },
      { request: `POST ${base}/${REPORT_ID}/action`, credentials: "include", body: measure },
      { request: `POST ${base}/${REPORT_ID}/rejection`, credentials: "include", body: reasons },
    ]);
  });

  it("on feedback carry the session cookie; a list names the outcome it asks for (S25c)", async () => {
    const reviewed = {
      feedback_id: FEEDBACK_ID,
      outcome: "dismissed",
      reviewed_at: "2026-12-22T09:00:00Z",
    };
    const mock = fetchAnswers(
      json({ items: [feedbackCase()], next_cursor: "f/2" }),
      json({ items: [], next_cursor: null }),
      json({ items: [], next_cursor: null }),
      json(reviewed),
    );

    expect((await listFeedback(null)).next_cursor).toBe("f/2");
    await listFeedback(null, "f/2");
    await listFeedback("kept", "f/3");
    expect((await reviewFeedback(FEEDBACK_ID, "dismissed")).outcome).toBe("dismissed");

    const base = `http://api.test/v1/moderation/feedback`;
    expect(sentBy(mock)).toEqual([
      { request: `GET ${base}`, credentials: "include", body: null },
      { request: `GET ${base}?cursor=f%2F2`, credentials: "include", body: null },
      { request: `GET ${base}?outcome=kept&cursor=f%2F3`, credentials: "include", body: null },
      {
        request: `POST ${base}/${FEEDBACK_ID}/review`,
        credentials: "include",
        body: { outcome: "dismissed" },
      },
    ]);
  });
});
