// Synthetic API answers for the tests: fictional persons, invented text.
import type { components } from "@/lib/api/schema";

type Schemas = components["schemas"];

export const QUERY_ID = "11111111-1111-4111-8111-111111111111";
export const PERSON_ID = "22222222-2222-4222-8222-222222222222";
export const HYPOTHESIS = "Il faut repousser l’âge de départ à la retraite";

export function passageId(rank: number): string {
  return `00000000-0000-4000-8000-${String(rank).padStart(12, "0")}`;
}

export function passage(
  rank: number,
  label: Schemas["StanceLabel"] | null,
  changes: Partial<Schemas["ClaimPassageOut"]> = {},
): Schemas["ClaimPassageOut"] {
  const text = `Passage ${rank} : je soutiens cette réforme des retraites.`;
  return {
    rank,
    passage_id: passageId(rank),
    statement_id: `33333333-3333-4333-8333-${String(rank).padStart(12, "0")}`,
    text,
    language: "fr",
    spoken: "2026-11-26",
    layer: "curated",
    verification_level: "official",
    contributor: "bot:exemple",
    contributor_profile: false,
    source: {
      kind: "parliament_record",
      url: "https://exemple.example/seance/1",
      title: "Séance du 26 novembre 2026",
      publisher: "Assemblée fictive",
      license: "etalab-2.0",
    },
    moment: null,
    label,
    confidence: label === null ? null : 0.9,
    evidence: label === null || label === "off_topic" ? null : { start: 12, end: 23 },
    flags: [],
    cached: false,
    unclassified: label === null ? "pending" : null,
    error: null,
    ...changes,
  };
}

export const STATS: Schemas["StatsOut"] = {
  examined: 4,
  off_topic: 1,
  unclassified: {},
  source_kinds: { parliament_record: 4 },
  missing: 0,
};

export function claim(changes: Partial<Schemas["ClaimOut"]> = {}): Schemas["ClaimOut"] {
  return {
    query_id: QUERY_ID,
    person_id: PERSON_ID,
    hypothesis: HYPOTHESIS,
    filters: {},
    created_at: "2026-12-09T09:00:00Z",
    passages: [passage(1, null), passage(2, null), passage(3, null)],
    conclusion: null,
    summary: null,
    stats: { ...STATS, examined: 3, off_topic: 0, unclassified: { pending: 3 } },
    // The method of the search, as the API stores it: it names its summary writer, if any.
    method: {
      summary: { engine: "exemple", engine_version: "modele-1", prompt_version: "summary_v1" },
    },
    method_version: "0123456789ab",
    ...changes,
  };
}

/** The address of a tweet, as the API keeps it: an invented account and an invented id. */
export const TWEET_URL = "https://x.com/compte_fictif/status/1890000000000000001";

/** The source of a published tweet, as a search result gives it. */
export const TWEET_SOURCE: Schemas["PassageSourceOut"] = {
  kind: "social_post",
  url: TWEET_URL,
  title: null,
  publisher: "X",
  license: null,
};

export const PERSON: Schemas["PersonDetailOut"] = {
  id: PERSON_ID,
  display_name: "Personne A",
  wikidata_qid: "Q100000001",
  party: { label: "Parti fictif", wikidata_qid: null, role: "member", start: "2020", end: null },
  affiliations: [],
  coverage: { statements: 12, passages: 30, first_date: "2024", last_date: "2026-03-10" },
  x_accounts: [],
};

export function covered(
  id: string,
  display_name: string,
  statements: number,
  party: string | null = null,
): Schemas["CoveredPersonOut"] {
  return {
    id,
    display_name,
    wikidata_qid: null,
    party:
      party === null
        ? null
        : { label: party, wikidata_qid: null, role: "member", start: null, end: null },
    statements,
  };
}

export function conclusion(
  supports: number,
  contradicts: number,
  nuanced = 0,
): Schemas["ConclusionOut"] {
  const total = supports + contradicts;
  const majority =
    supports === contradicts ? null : supports > contradicts ? "supports" : "contradicts";
  const share =
    total === 0 ? 50 : Math.floor((Math.max(supports, contradicts) * 100) / total + 0.5);
  return {
    majority,
    share_percent: majority === null ? 50 : share,
    counts: { supports, contradicts, nuanced, off_topic: 0 },
    formula: "conclusion@1",
  };
}

/** A fetch answer as the API gives it. */
export function json(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: {
      "content-type": status >= 400 ? "application/problem+json" : "application/json",
      ...headers,
    },
  });
}

export function problem(status: number, extra: Record<string, unknown> = {}): Response {
  return json(
    { type: "about:blank", title: "Error", status, instance: "/v1/test", ...extra },
    status,
  );
}

/** A stream answer: each event on its own lines, as the API sends them. */
export function eventStream(events: Schemas["ClaimStreamEvent"][]): Response {
  const text = events
    .map((item) => `event: ${item.event}\ndata: ${JSON.stringify(item.data)}\n\n`)
    .join(": ping\n\n");
  return new Response(text, { status: 200, headers: { "content-type": "text/event-stream" } });
}

export const STATEMENT_ID = "33333333-3333-4333-8333-000000000003";

/** A statement of three passages by "Personne A", between two other speakers. */
export function statement(): Schemas["StatementOut"] {
  const other = (name: string, text: string, n: number): Schemas["ContextPassageOut"] => ({
    statement_id: `55555555-5555-4555-8555-${String(n).padStart(12, "0")}`,
    passage_id: `66666666-6666-4666-8666-${String(n).padStart(12, "0")}`,
    person: { id: `77777777-7777-4777-8777-${String(n).padStart(12, "0")}`, display_name: name },
    text,
    start_ms: null,
  });
  return {
    id: STATEMENT_ID,
    text: "Premier passage. Deuxième passage. Troisième passage.",
    language: "fr",
    spoken_date: "2026-11-26",
    start_ms: null,
    end_ms: null,
    moment: null,
    source_record_id: null,
    verification_level: "official",
    layer: "curated",
    contributor: "bot:exemple",
    contributor_kind: "bot",
    contributor_profile: false,
    person: { id: PERSON_ID, display_name: "Personne A" },
    source: {
      id: "88888888-8888-4888-8888-888888888888",
      kind: "parliament_record",
      url: "https://exemple.example/seance/1",
      title: "Séance du 26 novembre 2026",
      published_date: "2026-11-26",
      publisher: "Assemblée fictive",
      license: "etalab-2.0",
    },
    archives: [],
    passages: [1, 2, 3].map((ordinal) => ({
      id: passageId(ordinal),
      ordinal,
      text: ["Premier passage.", "Deuxième passage.", "Troisième passage."][ordinal - 1]!,
      char_start: null,
      char_end: null,
    })),
    context: {
      before: [
        other("Personne B", "Question posée avant.", 1),
        other("Personne C", "Remarque juste avant.", 2),
      ],
      after: [other("Personne B", "Réponse donnée après.", 3)],
    },
    replies: [],
  };
}

/**
 * A string as Testing Library reads it on the page: it collapses every whitespace of the
 * document, non-breaking spaces included, to plain spaces before it compares.
 */
export function onPage(text: string): string {
  return text.replace(/\s+/g, " ").trim();
}

/** One version of a statement, as its history lists it: the first one created it. */
export function revision(
  number: number,
  changes: Partial<Schemas["RevisionOut"]> = {},
): Schemas["RevisionOut"] {
  return {
    revision: number,
    created_at: `2026-12-0${number}T09:30:00Z`,
    reason: number === 1 ? "import by bot:exemple (adaptateur 1)" : "coquille corrigée",
    author: { handle: "bot:exemple", kind: "bot" },
    created: number === 1,
    text_diff: null,
    changes: [],
    technical: false,
    withheld: false,
    ...changes,
  };
}

export const METHODOLOGY: Schemas["MethodologyOut"] = {
  method_version: "0123456789ab",
  method: {
    retrieval: "hybrid-rrf@2",
    embedder: "exemple/embedder@abc123",
    reranker: null,
    passages: 20,
    stance: { engine: "exemple", engine_version: "modele-1", prompt_version: "stance_v2" },
    min_confidence: 0.6,
    conclusion: "conclusion@1",
    conclusion_minimum: 3,
    min_statement_words: 12,
    summary: { engine: "exemple", engine_version: "modele-1", prompt_version: "summary_v1" },
  },
};

/** The themes of "Personne A", as the API lists them: the most present first. */
export const TOPICS: Schemas["PersonTopicOut"][] = [
  {
    slug: "retraites",
    label: "Retraites",
    definition: "L’âge légal de départ à la retraite et les pensions.",
    passages: 12,
  },
  { slug: "sante", label: "Santé", definition: "L’hôpital et les médecins.", passages: 1 },
];

/** One statement of a timeline; invented words of a fictional person. */
export function timelineItem(
  n: number,
  changes: Partial<Schemas["TimelineItemOut"]> = {},
): Schemas["TimelineItemOut"] {
  return {
    statement_id: `33333333-3333-4333-8333-${String(n).padStart(12, "0")}`,
    spoken_date: "2026-03-10",
    excerpt: {
      text: `Propos ${n} : les petites pensions doivent suivre les prix.`,
      cut_before: false,
      cut_after: false,
    },
    verification_level: "official",
    layer: "curated",
    contributor: "bot:exemple",
    contributor_profile: false,
    source: {
      kind: "parliament_record",
      url: "https://exemple.example/seance/1",
      title: "Séance du 10 mars 2026",
      publisher: "Assemblée fictive",
    },
    moment: null,
    topics: [{ slug: "retraites", label: "Retraites" }],
    ...changes,
  };
}

export function timeline(
  items: Schemas["TimelineItemOut"][] = [timelineItem(1)],
  next_cursor: string | null = null,
): Schemas["TimelineOut"] {
  return { items, next_cursor };
}

// --- Contributions (S24): a fictional contributor's proposals. ---

export const CONTRIBUTION_ID = "44444444-4444-4444-8444-444444444444";
export const CONTRIBUTOR = "camille-temoin";
/** A page of a fictional site: the domain .example is reserved for examples (RFC 2606). */
export const PAGE_URL = "https://journal.example/entretien";

/** A proposed statement, as its contributor reads it: invented words of a fictional person. */
export function statementContribution(
  changes: Partial<Schemas["StatementContributionOut"]> = {},
): Schemas["StatementContributionOut"] {
  return {
    id: CONTRIBUTION_ID,
    kind: "add_statement",
    version: 1,
    status: "submitted",
    created_at: "2026-12-18T10:00:00Z",
    decided_at: null,
    person: { id: PERSON_ID, name: "Personne A" },
    text: "Les petites pensions doivent suivre les prix, chaque année.",
    language: "fr",
    spoken_at: "2026-12-01",
    source: { url: PAGE_URL, kind: "press_article" },
    timestamp: null,
    attempts: 0,
    checks: [],
    statement_id: null,
    decision: null,
    appeal: null,
    batch_id: null,
    ...changes,
  };
}

export const BATCH_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";

/** A batch of entries, as its importer reads it (S37): four lines, none decided yet. */
export function batchContribution(
  changes: Partial<Schemas["BatchContributionOut"]> = {},
): Schemas["BatchContributionOut"] {
  return {
    id: BATCH_ID,
    kind: "import_batch",
    version: 1,
    status: "submitted",
    created_at: "2026-12-20T10:00:00Z",
    decided_at: null,
    licence: "cc-by-4.0",
    entries: 4,
    skipped: [],
    published: null,
    decision: null,
    appeal: null,
    ...changes,
  };
}

/** A proposed person, as its contributor reads it: fictional, with an invented Wikidata id. */
export function personContribution(
  changes: Partial<Schemas["PersonContributionOut"]> = {},
): Schemas["PersonContributionOut"] {
  return {
    id: "55555555-5555-4555-8555-555555555555",
    kind: "add_person",
    version: 1,
    status: "submitted",
    created_at: "2026-12-18T11:00:00Z",
    decided_at: null,
    proposed_person: {
      name: "Personne B",
      public_role: "Maire d’une commune fictive.",
      source_url: "https://commune.example/maire",
      wikidata_qid: "Q100000002",
    },
    person: null,
    decision: null,
    appeal: null,
    ...changes,
  };
}

export const DECISION_ID = "66666666-6666-4666-8666-666666666666";

/** A moderator's decision on a contribution, as its contributor reads it (S25, S25c). */
export function contributorDecision(
  changes: Partial<Schemas["DecisionOut"]> = {},
): Schemas["DecisionOut"] {
  return {
    id: DECISION_ID,
    action: "reject",
    facts: "Les mots ne sont qu’une partie d’une phrase de la personne.",
    ground: "Règles de contribution, point 3 : une phrase entière.",
    decided_at: "2026-12-19T09:00:00Z",
    automated: false,
    appealable_until: null,
    final: false,
    ...changes,
  };
}

/** A contributor's public profile: one published statement of a fictional person. */
export function contributorProfile(
  changes: Partial<Schemas["ContributorProfileOut"]> = {},
): Schemas["ContributorProfileOut"] {
  return {
    handle: CONTRIBUTOR,
    since: "2026-12",
    deleted: false,
    published: 1,
    moderated: 0,
    statements: [
      {
        statement_id: STATEMENT_ID,
        person: { id: PERSON_ID, name: "Personne A" },
        spoken_date: "2026-12-01",
        excerpt: {
          text: "Les petites pensions doivent suivre les prix, chaque année.",
          cut_before: false,
          cut_after: false,
        },
        verification_level: "auto_verified",
        source: {
          kind: "press_article",
          url: PAGE_URL,
          title: "Entretien fictif",
          publisher: "Journal fictif",
        },
        moment: null,
      },
    ],
    next_cursor: null,
    ...changes,
  };
}

/** A contributor's appeal of a refusal, as a moderator reads it (S25c): invented words. */
export function moderationAppeal(
  changes: Partial<Schemas["ModerationAppealOut"]> = {},
): Schemas["ModerationAppealOut"] {
  return {
    id: "88888888-8888-4888-8888-888888888888",
    decision_id: DECISION_ID,
    created_at: "2026-12-20T08:00:00Z",
    explanation: "Les mots sont dans l’article, au deuxième paragraphe : relisez la page.",
    ...changes,
  };
}

export const APPEAL_ID = "99999999-9999-4999-8999-999999999999";
export const HIDDEN_STATEMENT_ID = "33333333-3333-4333-8333-000000000009";

/** The hide of a statement, as a moderator reads it (S25c). */
export function hideDecision(
  changes: Partial<Schemas["ReviewDecisionOut"]> = {},
): Schemas["ReviewDecisionOut"] {
  return {
    id: DECISION_ID,
    action: "hide",
    facts: "Les mots publiés sont ceux d’un autre orateur de la séance fictive.",
    ground: "Règles de contribution, point 2 : les mots de la personne seulement.",
    attestations: [],
    decided_at: "2026-12-19T09:00:00Z",
    ...changes,
  };
}

/** An open appeal of a hidden statement, as the moderators' desk lists it (S25c). */
export function statementAppeal(
  changes: Partial<Schemas["StatementAppealOut"]> = {},
): Schemas["StatementAppealOut"] {
  return {
    id: APPEAL_ID,
    created_at: "2026-12-20T08:00:00Z",
    statement: {
      id: HIDDEN_STATEMENT_ID,
      text: "Les petites pensions doivent suivre les prix, chaque année.",
      language: "fr",
      visibility: "hidden_moderated",
    },
    person_name: "Personne A",
    contested: hideDecision(),
    ...changes,
  };
}

/** An appeal of a hidden statement, as a moderator reads it (S25c): invented words. */
export function appealFile(
  changes: Partial<Schemas["AppealFileOut"]> = {},
): Schemas["AppealFileOut"] {
  return {
    id: APPEAL_ID,
    decision_id: DECISION_ID,
    status: "open",
    created_at: "2026-12-20T08:00:00Z",
    decided_at: null,
    outcome_id: null,
    explanation: "Ce sont bien les mots de la personne : la vidéo de la séance le montre.",
    statement: statementAppeal().statement,
    person_name: "Personne A",
    decisions: [hideDecision()],
    ...changes,
  };
}

export const REPORT_ID = "77777777-7777-4777-8777-777777777777";
export const OTHER_REPORT_ID = "77777777-7777-4777-8777-000000000002";

/** An open report as the moderators' desk lists it (S25c): never who sent it nor what they wrote. */
export function reportItem(
  changes: Partial<Schemas["ReportItemOut"]> = {},
): Schemas["ReportItemOut"] {
  return {
    id: REPORT_ID,
    created_at: "2026-12-21T09:00:00Z",
    category: "wrong_attribution",
    priority: true,
    status: "acknowledged",
    target_type: "statement",
    statement: {
      id: STATEMENT_ID,
      text: "Les petites pensions doivent suivre les prix, chaque année.",
      language: "fr",
      visibility: "public",
    },
    person_name: "Personne A",
    ...changes,
  };
}

/** A report as a moderator reads it (S25c): an invented notice by a fictional notifier. */
export function reportFile(
  changes: Partial<Schemas["ReportFileOut"]> = {},
): Schemas["ReportFileOut"] {
  const item = reportItem();
  return {
    id: REPORT_ID,
    created_at: item.created_at,
    category: item.category,
    priority: item.priority,
    status: "in_review",
    target_type: "statement",
    explanation: "Explication inventée : ces mots seraient ceux d’un autre orateur de la séance.",
    reporter_name: "Sacha Exemple",
    has_address: true,
    email_unreadable: false,
    decided_at: null,
    decision_id: null,
    statement: item.statement,
    passage_text: null,
    person_name: "Personne A",
    decisions: [],
    other_reports: [
      {
        id: OTHER_REPORT_ID,
        created_at: "2026-12-21T10:00:00Z",
        category: "out_of_context",
        status: "received",
      },
    ],
    ...changes,
  };
}

export const FEEDBACK_ID = "88888888-8888-4888-8888-888888888888";
export const OTHER_FEEDBACK_ID = "88888888-8888-4888-8888-000000000002";

/** A reader's feedback on a label, as the moderators' desk lists it (S25c): an invented comment. */
export function feedbackCase(
  changes: Partial<Schemas["FeedbackOut"]> = {},
): Schemas["FeedbackOut"] {
  return {
    id: FEEDBACK_ID,
    created_at: "2026-12-21T09:00:00Z",
    shown: "supports",
    method: { engine: "nli", engine_version: "nli-fictif@1", prompt_version: "nli.md@abc123" },
    suggested: "contradicts",
    comment: "Commentaire inventé : ce passage parle d’un autre sujet.",
    passage: {
      id: "99999999-9999-4999-8999-999999999999",
      text: "Les petites pensions doivent suivre les prix, chaque année.",
      language: "fr",
      visibility: "public",
      statement_id: STATEMENT_ID,
    },
    person_name: "Personne A",
    hypothesis: "il faut indexer les petites pensions sur les prix",
    review: null,
    ...changes,
  };
}

/** A held contribution in the moderation queue: invented words of a fictional person. */
export function queueItem(changes: Partial<Schemas["QueueItemOut"]> = {}): Schemas["QueueItemOut"] {
  return {
    id: CONTRIBUTION_ID,
    created_at: "2026-12-18T10:00:00Z",
    person: { id: PERSON_ID, name: "Personne A" },
    contributor_handle: CONTRIBUTOR,
    account_deleted: false,
    text: "Les petites pensions doivent suivre les prix, chaque année.",
    source_url: PAGE_URL,
    source_kind: "press_article",
    held_for: ["outside_quotation_marks"],
    appealed: false,
    ...changes,
  };
}

/** A batch of entries in the moderation queue (S37): four lines, one sampled line contradicted. */
export function batchItem(changes: Partial<Schemas["BatchItemOut"]> = {}): Schemas["BatchItemOut"] {
  return {
    id: BATCH_ID,
    status: "awaiting_review",
    created_at: "2026-12-20T10:00:00Z",
    importer_handle: CONTRIBUTOR,
    account_deleted: false,
    entries: 4,
    contradicted: 1,
    appealed: false,
    ...changes,
  };
}

export const IMPORT_ID = "88888888-8888-4888-8888-888888888888";

/** An entry of an import that waits (S35b): the correction of a statement of "Personne A". */
export function importItem(
  changes: Partial<Schemas["ImportItemOut"]> = {},
): Schemas["ImportItemOut"] {
  return {
    id: IMPORT_ID,
    created_at: "2026-12-20T10:00:00Z",
    bot_handle: "bot:exemple",
    kind: "correction",
    held_for: "publisher_unknown",
    person: { id: PERSON_ID, name: "Personne A" },
    text: "Nous ouvrirons deux classes dans le canton.",
    source_url: PAGE_URL,
    ...changes,
  };
}

export function importSide(
  changes: Partial<Schemas["ImportSideOut"]> = {},
): Schemas["ImportSideOut"] {
  return {
    person: { id: PERSON_ID, name: "Personne A" },
    text: "Nous ouvrirons une classe dans le canton.",
    language: "fr",
    spoken_at: "2026-11",
    start_ms: null,
    end_ms: null,
    source_url: PAGE_URL,
    source_title: "Conseil de canton",
    source_published_at: "2026-11-26",
    source_publisher: "Éditeur Exemple",
    source_licence: "etalab-2.0",
    ...changes,
  };
}

export function importSheet(
  changes: Partial<Schemas["ImportSheetOut"]> = {},
): Schemas["ImportSheetOut"] {
  return {
    id: IMPORT_ID,
    status: "awaiting_review",
    created_at: "2026-12-20T10:00:00Z",
    bot_handle: "bot:exemple",
    kind: "correction",
    held_for: "publisher_unknown",
    statement_id: STATEMENT_ID,
    hidden: false,
    before: importSide(),
    after: importSide({
      text: "Nous ouvrirons deux classes dans le canton.",
      source_publisher: null,
    }),
    changed: ["text", "source_publisher"],
    shared_by: 12,
    refusal: null,
    needs: ["persons_words", "read_at_source"],
    seen: "a".repeat(64),
    decisions: [],
    ...changes,
  };
}

/** A line of a batch: invented words of a fictional person, on a page of a fictional site. */
export function batchEntry(n: number): Schemas["EntryOut"] {
  return {
    text: `Nous ouvrirons ${n} classes de plus dans le canton l’an prochain.`,
    language: "fr",
    source_url: `${PAGE_URL}-${n}`,
    source_kind: "press_article",
    spoken_at: null,
    start_ms: null,
    end_ms: null,
  };
}

/** The person a line of a batch names: "Personne A", or a person the site no longer presents. */
export const LINE_PERSON: Schemas["LinePersonOut"] = {
  wikidata_qid: "Q100000001",
  id: PERSON_ID,
  name: "Personne A",
};
export const GONE_PERSON: Schemas["LinePersonOut"] = {
  wikidata_qid: "Q100000003",
  id: null,
  name: null,
};

/** A line of a batch, as a page of its entries gives it. */
export function batchLine(n: number, person = LINE_PERSON): Schemas["BatchLineOut"] {
  return { line: n, person, entry: batchEntry(n) };
}

/**
 * A batch as a moderator reads it (S37): line 2 contradicted by its page, line 1 found; line 1
 * names a person the site no longer presents.
 */
export function batchSheet(
  changes: Partial<Schemas["BatchSheetOut"]> = {},
): Schemas["BatchSheetOut"] {
  return {
    id: BATCH_ID,
    status: "awaiting_review",
    created_at: "2026-12-20T10:00:00Z",
    importer_handle: CONTRIBUTOR,
    account_deleted: false,
    licence: "cc-by-4.0",
    entries: 4,
    skipped: 1,
    statements: 0,
    contradicted: true,
    sample: [
      {
        line: 2,
        person: LINE_PERSON,
        entry: batchEntry(2),
        verdict: "contradicted",
        checks: [{ kind: "text_match", result: "fail", code: "not_found", details: { line: "2" } }],
      },
      {
        line: 1,
        person: GONE_PERSON,
        entry: batchEntry(1),
        verdict: "found",
        checks: [{ kind: "text_match", result: "pass", code: "verbatim", details: { line: "1" } }],
      },
    ],
    earlier: [],
    decisions: [],
    appeal: null,
    ...changes,
  };
}

/** A held contribution as a moderator reads it: its words were found outside quotation marks. */
export function reviewItem(
  changes: Partial<Schemas["ReviewItemOut"]> = {},
): Schemas["ReviewItemOut"] {
  return {
    id: CONTRIBUTION_ID,
    status: "awaiting_review",
    created_at: "2026-12-18T10:00:00Z",
    person: { id: PERSON_ID, name: "Personne A" },
    contributor_handle: CONTRIBUTOR,
    account_deleted: false,
    entry: {
      text: "Les petites pensions doivent suivre les prix, chaque année.",
      language: "fr",
      source_url: PAGE_URL,
      source_kind: "press_article",
      spoken_at: "2026-12-01",
      start_ms: null,
      end_ms: null,
    },
    checks: [
      { kind: "publisher_allowlist", result: "pass", code: "registered", details: {} },
      {
        kind: "text_match",
        result: "needs_review",
        code: "outside_quotation_marks",
        details: { score: 1 },
      },
    ],
    overlaps: [],
    evidence: {
      final_url: PAGE_URL,
      captured_at: "2026-12-18T10:00:05Z",
      content_type: "text/html",
    },
    decisions: [],
    appeal: null,
    ...changes,
  };
}

/** What an approval of `reviewItem()` would publish: the page's words, once attested. */
export function preview(changes: Partial<Schemas["PreviewOut"]> = {}): Schemas["PreviewOut"] {
  return {
    findings: [
      { kind: "text_match", result: "needs_review", code: "outside_quotation_marks", also: [] },
    ],
    basis: {
      approvable: true,
      text: "Les petites pensions doivent suivre les prix, chaque année.",
      from_page: true,
      needs: ["persons_words"],
      refusal: null,
    },
    page: [
      "Entretien fictif.",
      "Selon elle, les petites pensions doivent suivre les prix, chaque année.",
    ],
    ...changes,
  };
}

export const PROPOSED_PERSON_ID = "55555555-5555-4555-8555-555555555555";
export const PROPOSED_QID = "Q100000002";

/** A proposed person as a moderator reads it (S25): a fictional mayor, with its Wikidata item. */
export function proposedPerson(
  changes: Partial<Schemas["ProposedPersonItemOut"]> = {},
): Schemas["ProposedPersonItemOut"] {
  return {
    id: PROPOSED_PERSON_ID,
    status: "submitted",
    created_at: "2026-12-18T11:00:00Z",
    contributor_handle: CONTRIBUTOR,
    account_deleted: false,
    proposed_person: {
      name: "Personne B",
      public_role: "Maire d’une commune fictive.",
      source_url: "https://commune.example/maire",
      wikidata_qid: PROPOSED_QID,
    },
    known: null,
    decisions: [],
    appealed: false,
    appeal: null,
    ...changes,
  };
}

/** What Wikidata says of `PROPOSED_QID`: a human, with two labels and a fictional party. */
export function personPreview(
  changes: Partial<Schemas["PersonPreviewOut"]> = {},
): Schemas["PersonPreviewOut"] {
  return {
    wikidata_qid: PROPOSED_QID,
    in_wikidata: true,
    human: true,
    names: ["Personne B", "Personne B. Exemple"],
    aliases: ["P. B."],
    country_codes: ["FR"],
    affiliations: [
      {
        org_wikidata_qid: "Q100000099",
        org_label: "Parti fictif",
        role: "member",
        start: "2016",
        end: null,
      },
    ],
    known: null,
    an_actor_ref: null,
    reference_known: null,
    ...changes,
  };
}
