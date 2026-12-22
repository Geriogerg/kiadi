import { expect, test, type APIRequestContext } from "@playwright/test";
import { fr } from "../../src/i18n/fr";
import type { components } from "../../src/lib/api/schema";
import { API, header, signIn, WEB } from "./accounts";
import { accessible, address, CONTRIBUTION, QUOTED, signedUp, work } from "./contributions";
import { breaches, onPage } from "./support";

// A file of entries sent from the site and decided as a whole (roadmap S37): an importer (the
// test API gives an account the role at POST /__e2e/importer) sends a file with an error, reads
// its report, then a good file; the worker reads its sample on the pages of the fictional
// newspaper; the moderator reads the contradicted line first and accepts the batch; its lines
// are then on the importer's profile. The words are invented, of a fictional person.
type Schemas = components["schemas"];
const MODERATOR_EMAIL = "moderation-e2e@example.org";
const { importer: words, moderation } = fr;
const LICENCE = "cc-by-4.0";
// Not on the newspaper's page: the sample says the page contradicts it.
const ABSENT = "Nous fermerons la piscine du quartier dès le mois prochain.";
const FACTS =
  "L’échantillon montre une ligne contredite sur trois ; les deux autres sont à leur page.";
const GROUND = "Règles de contribution : un lot est accepté sur son échantillon vérifié.";

async function qidOf(request: APIRequestContext, name: string): Promise<string> {
  const response = await request.get(`${API}/v1/persons`, { params: { q: "personne" } });
  expect(response.ok()).toBe(true);
  const found = ((await response.json()) as Schemas["PersonListOut"]).persons.find(
    (person) => person.display_name === name,
  );
  expect(found?.wikidata_qid, name).toBeTruthy();
  return found!.wikidata_qid!;
}

/** A line of the file, in the format of the entries (docs/11-format-entree.md). */
function entry(qid: string, text: string, url: string, licence = LICENCE): string {
  return JSON.stringify({
    format: "paroles.statement/1",
    person: { wikidata_qid: qid },
    text,
    language: "fr",
    source: { url, kind: "press_article", license: licence },
    attribution: { method: "manual" },
    provenance: {
      adapter: "tableur-fictif",
      adapter_version: "1",
      retrieved_at: "2026-12-16T10:00:00+00:00",
    },
  });
}

function file(lines: string[]) {
  return {
    name: "lot.jsonl",
    mimeType: "application/x-ndjson",
    buffer: Buffer.from(`${lines.join("\n")}\n`, "utf-8"),
  };
}

test("an importer sends a file, and the moderation accepts it on its sample", async ({
  page,
  request,
  browser,
}) => {
  // Two browsers, two uploads, the worker and a decision: more than the usual time.
  test.slow();
  const found = await breaches(page);
  const who = await signedUp(page, request);
  const granted = await request.post(`${API}/__e2e/importer`, { params: { handle: who.handle } });
  expect(granted.ok()).toBe(true);
  const qid = await qidOf(request, "Personne B");

  await page.goto("/importer");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(words.title);
  const licence = page.getByRole("combobox", { name: words.licenceLabel });
  await licence.selectOption(LICENCE);
  await page.getByRole("checkbox", { name: words.declaration }).check();
  await accessible(page);

  // A line under another licence than the one declared: the whole file is refused, in words.
  await page
    .getByLabel(words.fileLabel)
    .setInputFiles(file([entry(qid, QUOTED, address("cite"), "cc0-1.0")]));
  await page.getByRole("button", { name: words.submit }).click();
  const report = page.getByRole("region", { name: words.report.title });
  await expect(report).toContainText(words.report.codes.licence_differs);
  await expect(page).toHaveURL(`${WEB}/importer`);
  await accessible(page);

  // Three good lines: two on a page that shows their words, one on a page that does not.
  await page
    .getByLabel(words.fileLabel)
    .setInputFiles(
      file([
        entry(qid, QUOTED, address("cite")),
        entry(qid, ABSENT, address("cite")),
        entry(qid, QUOTED, address("cite")),
      ]),
    );
  await page.getByRole("button", { name: words.submit }).click();
  await page.waitForURL(CONTRIBUTION);
  const batchId = page.url().split("/").pop()!;
  const status = page.getByRole("main").getByRole("status");
  await expect(status).toContainText(fr.contribution.batch.statuses.submitted);
  await accessible(page);

  // The worker reads the sample; the importer sees the batch wait, never its sample.
  await work(request);
  await page.reload();
  await expect(status).toContainText(fr.contribution.batch.statuses.awaiting_review);
  await expect(page.getByRole("main")).not.toContainText(ABSENT);

  // The moderator, in a browser of their own.
  const context = await browser.newContext({ baseURL: WEB });
  const desk = await context.newPage();
  const watched = await breaches(desk);
  await signIn(desk, request, MODERATOR_EMAIL);
  await header(desk).getByRole("link", { name: fr.account.nav.moderation }).click();
  await desk.waitForURL(`${WEB}/moderation`);
  const waiting = desk
    .getByRole("list", { name: moderation.batches.title })
    .locator(":scope > li")
    .filter({ hasText: `@${who.handle}` });
  await expect(waiting).toHaveCount(1);
  await expect(waiting).toContainText(moderation.batches.contradicted(1));
  await waiting.getByRole("link", { name: moderation.batches.batch(3) }).click();
  await desk.waitForURL(`${WEB}/moderation/lot/${batchId}`);

  await expect(desk.getByRole("main").getByRole("alert")).toContainText(
    moderation.batch.contradictedAlert,
  );
  const sample = desk.getByRole("list", { name: moderation.batch.sample });
  // The contradicted line comes first, with what its check found.
  const first = sample.getByRole("listitem", { name: /^Ligne / }).first();
  await expect(first).toContainText(moderation.batch.verdicts.contradicted);
  await expect(first).toContainText(onPage(ABSENT));
  await accessible(desk);

  await desk.getByRole("textbox", { name: moderation.item.facts }).fill(FACTS);
  await desk.getByRole("textbox", { name: moderation.item.ground }).fill(GROUND);
  await desk.getByRole("button", { name: moderation.batch.accept }).click();
  await expect(
    desk.getByRole("status").filter({ hasText: moderation.batch.accepted(2, 1) }),
  ).toBeVisible();
  await expect(desk.getByRole("button", { name: moderation.batch.withdraw })).toBeVisible();
  expect(watched).toEqual([]);
  await context.close();

  // The two lines its page shows are public, in the importer's name; the third is not.
  await page.goto(`/contributeur/${who.handle}`);
  await expect(page.getByText(fr.contributor.published(2))).toBeVisible();
  const statements = page.getByRole("region", { name: fr.contributor.statements });
  await expect(statements.getByRole("article")).toHaveCount(2);
  await expect(statements).not.toContainText(ABSENT);
  expect(found).toEqual([]);
});
