import { expect, test } from "@playwright/test";
import { fr } from "../../src/i18n/fr";
import { header, signIn, WEB } from "./accounts";
import { accessible, CONTRIBUTION, PAGES, signedUp } from "./contributions";
import { breaches, onPage } from "./support";

// A proposed person decided on the site (roadmap S25): a contributor proposes a person with a
// Wikidata item; the moderator account of the test API reads the item and adds the person; the
// person is then found by the search box. The test API never asks Wikidata: every item is a
// fictional human named "Élue fictive <QID>" (backend/tests/e2e_server.py), and each run draws
// a QID of its own, as the database outlives a run.
const MODERATOR_EMAIL = "moderation-e2e@example.org";
const { moderation } = fr;
const { personForm: form } = fr.contribution;
const FACTS = "L’élément Wikidata est celui de l’élue que la page de la commune présente.";
const GROUND = "Règles de contribution, point 4 : une personne publique, avec sa source.";

function drawnQid(): string {
  return `Q9${Date.now().toString().slice(-9)}`;
}

test("a moderator adds a proposed person, who is then found by the search box", async ({
  page,
  request,
  browser,
}) => {
  // Two browsers, a proposal, a decision and a search: more than the usual time.
  test.slow();
  const qid = drawnQid();
  const name = `Élue fictive ${qid}`;
  const found = await breaches(page);
  const who = await signedUp(page, request);
  await page.goto("/contribuer/personne");
  await page.getByRole("textbox", { name: form.nameLabel }).fill(name);
  await page.getByRole("textbox", { name: form.roleLabel }).fill("Maire d’une commune fictive.");
  await page.getByRole("textbox", { name: form.urlLabel }).fill(`${PAGES}maire/${qid}`);
  await page.getByRole("textbox", { name: form.qidLabel }).fill(qid);
  await page.getByRole("button", { name: form.submit }).click();
  await page.waitForURL(CONTRIBUTION);
  await expect(page.getByRole("main").getByRole("status")).toContainText(
    fr.contribution.person.waiting,
  );

  // The moderator, in a browser of their own.
  const context = await browser.newContext({ baseURL: WEB });
  const desk = await context.newPage();
  const watched = await breaches(desk);
  await signIn(desk, request, MODERATOR_EMAIL);
  await header(desk).getByRole("link", { name: fr.account.nav.moderation }).click();
  await desk.waitForURL(`${WEB}/moderation`);
  const proposed = desk
    .getByRole("list", { name: moderation.persons.title })
    .locator(":scope > li")
    .filter({ hasText: `@${who.handle}` });
  await expect(proposed).toHaveCount(1);
  await expect(proposed).toContainText(moderation.persons.qid(qid));
  await accessible(desk);
  await proposed.getByRole("link").click();
  await desk.waitForURL(/\/moderation\/personne\/[0-9a-f-]{36}$/);
  await expect(desk.getByRole("textbox", { name: moderation.person.qid })).toHaveValue(qid);

  await desk.getByRole("button", { name: moderation.person.read }).click();
  const item = desk.getByRole("region", { name: moderation.person.item });
  // The name proposed is one of the item's labels: it is chosen already.
  await expect(item.getByRole("radio", { name })).toBeChecked();
  await item.getByRole("radio", { name: moderation.person.kinds.politician }).check();
  await accessible(desk);
  await desk.getByRole("textbox", { name: moderation.item.facts }).fill(FACTS);
  await desk.getByRole("textbox", { name: moderation.item.ground }).fill(GROUND);
  await desk.getByRole("button", { name: moderation.person.accept }).click();
  await expect(desk.getByText(onPage(moderation.person.accepted))).toBeVisible();
  await expect(desk.getByText(onPage(moderation.item.notWaiting))).toBeVisible();
  await accessible(desk);
  expect(watched).toEqual([]);
  await context.close();

  // The contributor reads the decision, and the person's page.
  await page.reload();
  await expect(page.getByRole("main").getByRole("status").first()).toContainText(
    fr.contribution.person.publishedHelp,
  );
  await expect(
    page.getByRole("region", { name: fr.contribution.panel.decision.title }),
  ).toContainText(FACTS);
  await page.getByRole("link", { name: fr.contribution.person.seePerson }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(name);

  // Anyone finds them by the search box.
  await page.goto("/recherche");
  await page.getByRole("combobox", { name: fr.search.personLabel }).fill(qid.toLowerCase());
  await expect(page.getByRole("option", { name: new RegExp(`^${name}`) })).toBeVisible();
  await accessible(page);
  expect(found).toEqual([]);
});
