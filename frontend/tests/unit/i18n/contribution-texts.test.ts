import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { fr } from "@/i18n/fr";

// The closed lists of the contract (docs/schemas/openapi.json, `make gen-api`): the API says a
// refusal, a check or a status in a fixed word, and the site says each one in French. The types
// already refuse a missing word (`tsc`); this test also refuses a word the API no longer has.
const OPENAPI = path.join(process.cwd(), "..", "docs", "schemas", "openapi.json");
const schemas = (
  JSON.parse(readFileSync(OPENAPI, "utf-8")) as {
    components: { schemas: Record<string, { enum?: string[] }> };
  }
).components.schemas;

function wordsOf(name: string): string[] {
  const words = schemas[name]?.enum;
  if (words === undefined) throw new Error(`${name} is no closed list of the contract.`);
  return [...words].sort();
}

const { contribution } = fr;
// A sentence a reader understands: it starts with a capital, ends with a period, and holds no
// word of the code (`not_public`).
const SENTENCE = /^\p{Lu}[^_]*\.$/u;
const LABEL = /^\p{Lu}[^_.]*$/u;

describe("the texts of a contribution", () => {
  it.each([
    ["ProposalRefusal", contribution.refusals],
    ["PublicCheckCode", contribution.checks.codes],
    ["ContributionStatus", contribution.statuses],
    ["ContributionStatus", contribution.statusHelp],
    ["CheckKind", contribution.checks.kinds],
    ["CheckResult", contribution.checks.results],
    ["AppealStatus", contribution.appeal.yours.statuses],
  ])("say every word of %s, and no other", (name, texts) => {
    expect(Object.keys(texts).sort()).toEqual(wordsOf(name));
  });

  it("say what to do after each refusal, in a sentence of its own", () => {
    const texts = Object.values(contribution.refusals);
    for (const text of texts) expect(text).toMatch(SENTENCE);
    // Two refusals never read the same: the reader could not tell what to change.
    expect(new Set(texts).size).toBe(texts.length);
  });

  it("say why an appeal is refused, and where it stands, each in its own words", () => {
    const refusals = Object.values(contribution.appeal.refusals);
    for (const text of refusals) expect(text).toMatch(SENTENCE);
    expect(new Set(refusals).size).toBe(refusals.length);
    for (const text of Object.values(contribution.appeal.yours.statuses))
      expect(text).toMatch(LABEL);
  });

  it("invite to send a refused proposal again only when its reason can be corrected", () => {
    // `already_present`: the words are published with this source; sent again, refused again.
    expect(contribution.statusHelp.auto_rejected).toMatch(/Si cette raison se corrige/);
  });

  it("say what each check found in a sentence, and name its kind, result and status", () => {
    for (const text of Object.values(contribution.checks.codes)) expect(text).toMatch(SENTENCE);
    for (const text of Object.values(contribution.statusHelp)) expect(text).toMatch(SENTENCE);
    for (const text of [
      ...Object.values(contribution.checks.kinds),
      ...Object.values(contribution.checks.results),
      ...Object.values(contribution.statuses),
    ]) {
      expect(text).toMatch(LABEL);
    }
  });
});

// S25: what a moderator reads, said in French too; a word the API no longer has is refused.
describe("the texts of the moderation", () => {
  const { moderation } = fr;

  it.each([
    ["Attestation", moderation.attestations],
    ["ApprovalRefusal", moderation.refusals],
    ["ModerationActionKind", moderation.actions],
    ["Visibility", moderation.visibilities],
  ])("say every word of %s, and no other", (name, texts) => {
    expect(Object.keys(texts).sort()).toEqual(wordsOf(name));
  });

  it("say why an approval cannot publish, and what each attestation means, in sentences", () => {
    const texts = [
      ...Object.values(moderation.refusals),
      ...Object.values(moderation.attestations),
    ];
    for (const text of texts) expect(text).toMatch(SENTENCE);
    expect(new Set(texts).size).toBe(texts.length);
  });
});
