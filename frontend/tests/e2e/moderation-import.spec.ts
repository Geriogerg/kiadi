import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { fr } from "../../src/i18n/fr";
import { API, header, signIn, WEB } from "./accounts";
import { accessible } from "./contributions";
import { breaches } from "./support";

// The entries an import held, decided on the site (roadmap S35b): the test API imports two
// speeches of a fictional person from a publisher its registry does not know (POST
// /__e2e/import), which the import holds; the moderator approves one, found on the person's
// page then, and refuses the other, never public. The words are invented.
const MODERATOR_EMAIL = "moderation-e2e@example.org";
const { moderation } = fr;
const { import: texts, imports, item } = moderation;
const FACTS = "Les mots sont ceux du compte rendu fictif, lus à son adresse.";
const GROUND = "Règles de contribution : les mots exacts de la personne, à leur source.";

async function imported(request: APIRequestContext, words: string): Promise<void> {
  const response = await request.post(`${API}/__e2e/import`, { params: { words } });
  expect(response.ok()).toBe(true);
  expect(await response.json()).toMatchObject({ held_for_review: 1 });
}

/** From the queue to the page of the entry of these words. */
async function open(desk: Page, words: string): Promise<void> {
  await desk.goto("/moderation");
  const waiting = desk
    .getByRole("list", { name: imports.title })
    .getByRole("listitem")
    .filter({ hasText: words });
  await expect(waiting).toHaveCount(1);
  await expect(waiting).toContainText(imports.heldFor.publisher_unknown);
  await waiting.getByRole("link", { name: imports.item("new_statement", "Personne B") }).click();
  await desk.waitForURL(/\/moderation\/import\/[0-9a-f-]{36}$/);
  await expect(desk.getByRole("main")).toContainText(words);
}

test("a moderator approves an entry an import held, and refuses another", async ({
  page,
  request,
}) => {
  const found = await breaches(page);
  // Words of this run: the database outlives a test.
  const run = Date.now().toString(36);
  const kept = `Nous planterons mille arbres le long du canal, dossier ${run}.`;
  const dropped = `Nous fermerons le port de plaisance cet hiver, dossier ${run}.`;
  await imported(request, kept);
  await imported(request, dropped);
  await signIn(page, request, MODERATOR_EMAIL);
  await expect(header(page).getByRole("link", { name: fr.account.nav.moderation })).toBeVisible();

  await open(page, kept);
  await accessible(page);
  await page.getByRole("textbox", { name: item.facts }).fill(FACTS);
  await page.getByRole("textbox", { name: item.ground }).fill(GROUND);
  await page.getByRole("button", { name: item.approve }).click();
  await expect(page.getByRole("main").getByRole("alert")).toHaveText(item.missingAttestations);
  for (const attestation of Object.values(moderation.attestations)) {
    await page.getByRole("checkbox", { name: attestation }).check();
  }
  await page.getByRole("button", { name: item.approve }).click();
  await expect(page.getByRole("status").filter({ hasText: texts.published })).toBeVisible();
  await expect(page.getByText(texts.notWaiting)).toBeVisible();
  await accessible(page);
  const person = await page
    .getByRole("main")
    .getByRole("link", { name: "Personne B" })
    .getAttribute("href");
  await page.getByRole("link", { name: item.seePublished }).click();
  await page.waitForURL(/\/parole\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("main")).toContainText(kept);

  await open(page, dropped);
  await page.getByRole("textbox", { name: item.facts }).fill(FACTS);
  await page.getByRole("textbox", { name: item.ground }).fill(GROUND);
  await page.getByRole("button", { name: item.reject }).click();
  await expect(page.getByRole("status").filter({ hasText: texts.refusedNew })).toBeVisible();

  await page.goto(`${WEB}${person}`);
  await expect(page.getByRole("main")).toContainText(kept);
  await expect(page.getByRole("main")).not.toContainText(dropped);
  expect(found).toEqual([]);
});
