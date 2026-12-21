import { expect, test, type Browser, type Page } from "@playwright/test";
import { fr } from "../../src/i18n/fr";
import { header, signIn, WEB } from "./accounts";
import {
  accessible,
  address,
  CONTRIBUTION,
  propose,
  signedUp,
  UNQUOTED,
  work,
} from "./contributions";
import { breaches, onPage } from "./support";

// The moderation of held contributions (roadmap S25): a contributor's proposal the checks held
// (words outside quotation marks), decided by the moderator account of the test API
// (backend/tests/e2e_server.py, a fictional address) in a browser of its own, then read by its
// contributor with the decision.
const MODERATOR_EMAIL = "moderation-e2e@example.org";
const { moderation } = fr;
const { statuses } = fr.contribution;
const FACTS =
  "La députée parle en son nom, dans un entretien : le journal la cite sans guillemets.";
const GROUND = "Règles de contribution, point 2 : les mots de la personne seulement.";
const { appeal } = fr.contribution;
const WHY = "La députée parle en son nom dans tout l’entretien : relisez la page.";

/**
 * A second browser, signed in as the moderator, on the page of the held contribution; what
 * breaches its content security policy.
 */
async function moderatorDesk(
  browser: Browser,
  request: Parameters<typeof signIn>[1],
  handle: string,
): Promise<{ desk: Page; watched: string[] }> {
  const context = await browser.newContext({ baseURL: WEB });
  const desk = await context.newPage();
  const watched = await breaches(desk);
  await signIn(desk, request, MODERATOR_EMAIL);
  await expect(header(desk).getByRole("link", { name: fr.nav.contribute })).toHaveCount(0);
  await header(desk).getByRole("link", { name: fr.account.nav.moderation }).click();
  await desk.waitForURL(`${WEB}/moderation`);
  const queue = desk.getByRole("list", { name: moderation.queue.title });
  const held = queue.locator(":scope > li").filter({ hasText: `@${handle}` });
  await expect(held).toHaveCount(1);
  await expect(held).toContainText(onPage(fr.contribution.checks.codes.outside_quotation_marks));
  await accessible(desk);
  await held.getByRole("link").click();
  await desk.waitForURL(/\/moderation\/contribution\/[0-9a-f-]{36}$/);
  return { desk, watched };
}

async function decide(desk: Page): Promise<void> {
  await desk.getByRole("textbox", { name: moderation.item.facts }).fill(FACTS);
  await desk.getByRole("textbox", { name: moderation.item.ground }).fill(GROUND);
}

test("a moderator approves a held contribution; its contributor reads the decision", async ({
  page,
  request,
  browser,
}) => {
  const found = await breaches(page);
  const who = await signedUp(page, request);
  await propose(page, address("resume"), UNQUOTED);
  await page.waitForURL(CONTRIBUTION);
  await work(request);
  const status = page.getByRole("main").getByRole("status");
  await expect(status).toContainText(statuses.awaiting_review);

  const { desk, watched } = await moderatorDesk(browser, request, who.handle);
  await desk.getByRole("button", { name: moderation.item.preview }).click();
  const toPublish = desk.getByRole("region", { name: moderation.item.toPublish });
  // The words found on the kept copy, outside its quotation marks: the page's own characters.
  await expect(toPublish).toContainText("Les petites pensions suivront les prix chaque année");
  await expect(toPublish).toContainText(onPage(moderation.item.fromPage));
  await accessible(desk);
  await decide(desk);
  await desk.getByRole("checkbox", { name: moderation.attestations.persons_words }).check();
  await desk.getByRole("button", { name: moderation.item.approve }).click();
  await expect(desk.getByRole("link", { name: moderation.item.seePublished })).toBeVisible();
  await expect(desk.getByText(onPage(moderation.item.notWaiting))).toBeVisible();
  await accessible(desk);
  expect(watched).toEqual([]);

  // The contributor's page, read again, shows the decision and its reasons.
  await page.reload();
  await expect(page.getByRole("main").getByRole("status").first()).toContainText(
    statuses.published,
  );
  const decision = page.getByRole("region", { name: fr.contribution.panel.decision.title });
  await expect(decision).toContainText(FACTS);
  await expect(decision).toContainText(GROUND);
  await expect(decision).toContainText(fr.contribution.panel.decision.byPerson);
  await page.getByRole("link", { name: fr.contribution.panel.published }).click();
  await expect(page.getByRole("main")).toContainText(onPage(UNQUOTED));
  await accessible(page);
  expect(found).toEqual([]);
  await desk.context().close();
});

test("a moderator refuses a held contribution with both reasons; its contributor appeals once, and the answer publishes it", async ({
  page,
  request,
  browser,
}) => {
  const who = await signedUp(page, request);
  await propose(page, address("resume"), UNQUOTED);
  await page.waitForURL(CONTRIBUTION);
  await work(request);
  await expect(page.getByRole("main").getByRole("status")).toContainText(statuses.awaiting_review);

  const { desk } = await moderatorDesk(browser, request, who.handle);
  await desk.getByRole("button", { name: moderation.item.reject }).click();
  // In the page: the router of the site announces in an alert of its own.
  await expect(desk.getByRole("main").getByRole("alert")).toHaveText(
    onPage(moderation.item.missingReasons),
  );
  await decide(desk);
  await desk.getByRole("button", { name: moderation.item.reject }).click();
  await expect(desk.getByText(onPage(moderation.item.rejected))).toBeVisible();

  await page.reload();
  await expect(page.getByRole("main").getByRole("status").first()).toContainText(statuses.rejected);
  await expect(
    page.getByRole("region", { name: fr.contribution.panel.decision.title }),
  ).toContainText(FACTS);

  // S25c: the contributor contests the refusal from the page, once, until its last day.
  const contest = page.getByRole("region", { name: appeal.title });
  await expect(contest).toContainText(onPage(appeal.outside));
  await accessible(page);
  await contest.getByRole("textbox", { name: appeal.label }).fill(WHY);
  await contest.getByRole("button", { name: appeal.send }).click();
  await expect(page.getByRole("main").getByRole("status").first()).toContainText(
    onPage(appeal.waiting),
  );
  await expect(page.getByRole("region", { name: appeal.yours.title })).toContainText(WHY);
  await expect(page.getByRole("region", { name: appeal.title })).toHaveCount(0);
  await expect(page.getByRole("button", { name: fr.contribution.panel.withdraw })).toHaveCount(0);

  // The desk flags the reopened contribution and shows the appeal; the answer publishes it.
  await header(desk).getByRole("link", { name: fr.account.nav.moderation }).click();
  await desk.waitForURL(`${WEB}/moderation`);
  const reopened = desk
    .getByRole("list", { name: moderation.queue.title })
    .locator(":scope > li")
    .filter({ hasText: `@${who.handle}` });
  await expect(reopened).toContainText(onPage(moderation.queue.appealed));
  await reopened.getByRole("link").click();
  await desk.waitForURL(/\/moderation\/contribution\/[0-9a-f-]{36}$/);
  await expect(desk.getByRole("region", { name: moderation.appeal.title })).toContainText(WHY);
  await accessible(desk);
  await desk.getByRole("button", { name: moderation.item.preview }).click();
  await decide(desk);
  await desk.getByRole("checkbox", { name: moderation.attestations.persons_words }).check();
  await desk.getByRole("button", { name: moderation.item.approve }).click();
  await expect(desk.getByRole("link", { name: moderation.item.seePublished })).toBeVisible();

  await page.reload();
  await expect(page.getByRole("main").getByRole("status").first()).toContainText(
    statuses.published,
  );
  await expect(page.getByRole("region", { name: appeal.yours.title })).toContainText(
    onPage(appeal.yours.statuses.reversed),
  );
  await accessible(page);
  await desk.context().close();
});
