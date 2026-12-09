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
    source: {
      kind: "parliament_record",
      url: "https://exemple.example/seance/1",
      title: "Séance du 26 novembre 2026",
      publisher: "Assemblée fictive",
      license: "etalab-2.0",
    },
    label,
    confidence: label === null ? null : 0.9,
    evidence: label === null || label === "off_topic" ? null : { start: 13, end: 23 },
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
    method: {},
    method_version: "0123456789ab",
    ...changes,
  };
}

export const PERSON: Schemas["PersonDetailOut"] = {
  id: PERSON_ID,
  display_name: "Personne A",
  wikidata_qid: "Q100000001",
  party: { label: "Parti fictif", wikidata_qid: null, role: "member", start: "2020", end: null },
  affiliations: [],
};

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
