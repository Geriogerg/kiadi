import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { fr } from "../../src/i18n/fr";
import { API, newcomer, signIn, WEB } from "./accounts";
import {
  accessible,
  address,
  CONTRIBUTION,
  propose,
  QUOTED,
  signedUp,
  work,
} from "./contributions";
import { breaches, onPage } from "./support";

// Reports on the site (roadmap S25c, AC1 and AC2): a reader reports a published contribution
// with an address of their own; the moderator account of the test API reads the report and
// hides the statement; its contributor appeals from the page of the contribution; the moderator
// restores it. The reader is told each decision on their report, the contributor each decision
// on their words. Invented words; fictional persons and addresses.
const MODERATOR_EMAIL = "moderation-e2e@example.org";
const { moderation } = fr;
const NOTIFIER_NAME = "Sacha Exemple";
const NOTICE = "Ces mots seraient ceux d’un autre orateur de la séance (jeu de test).";
const FACTS = "Les mots publiés semblent être ceux d’un autre orateur de la séance fictive.";
const GROUND = "Règles de contribution, point 2 : les mots de la personne seulement.";
const RESTORED = "La page de l’article cite bien ces mots, entre guillemets, à la personne.";
const WHY = "Ce sont bien ses mots : l’article les cite entre guillemets, relisez la page.";

/** The subject of the last mail the test API sent to `to`. */
async function lastSubject(request: APIRequestContext, to: string): Promise<string> {
  const response = await request.get(`${API}/__e2e/outbox`, { params: { to } });
  expect(response.ok()).toBe(true);
  return ((await response.json()) as { subject: string }).subject;
}

async function reasons(desk: Page, facts: string): Promise<void> {
  await desk.getByRole("textbox", { name: moderation.item.facts }).fill(facts);
  await desk.getByRole("textbox", { name: moderation.item.ground }).fill(GROUND);
}

test("a reader's report hides a contribution; its contributor appeals, the restore tells both again", async ({
  page,
  request,
  browser,
}) => {
  const found = await breaches(page);
  await signedUp(page, request);
  await propose(page, address("cite"), QUOTED);
  await page.waitForURL(CONTRIBUTION);
  const contribution = page.url();
  await work(request);
  await expect(page.getByRole("main").getByRole("status").first()).toContainText(
    fr.contribution.statuses.published,
  );
  await page.getByRole("link", { name: fr.contribution.panel.published }).click();
  await page.waitForURL(/\/parole\/[0-9a-f-]{36}$/);
  const statement = page.url();

  // A reader, in a browser of their own, reports the statement with an address.
  const reading = await browser.newContext({ baseURL: WEB });
  const reader = await reading.newPage();
  const notifier = newcomer().email;
  await reader.goto(statement);
  await reader.getByRole("link", { name: fr.statement.report, exact: true }).click();
  await reader.waitForURL(/\/signaler\?parole=[0-9a-f-]{36}$/);
  await reader
    .getByRole("combobox", { name: fr.report.categoryLabel })
    .selectOption({ label: fr.report.categories.wrong_attribution });
  await reader.getByRole("textbox", { name: fr.report.explanationLabel }).fill(NOTICE);
  await reader.getByRole("textbox", { name: fr.report.nameLabel }).fill(NOTIFIER_NAME);
  await reader.getByRole("textbox", { name: fr.report.emailLabel }).fill(notifier);
  await reader.getByRole("checkbox", { name: fr.report.goodFaith }).check();
  await reader.getByRole("button", { name: fr.report.submit }).click();
  const receipt = reader.getByRole("status").filter({ hasText: fr.intake.reference });
  const reference = ((await receipt.locator("code").textContent()) ?? "").trim();
  expect(reference).toMatch(/^[0-9a-f-]{36}$/);
  await reading.close();

  // The moderator lists the reports, then reads this one only when asked, and hides it.
  const desking = await browser.newContext({ baseURL: WEB });
  const desk = await desking.newPage();
  const watched = await breaches(desk);
  await signIn(desk, request, MODERATOR_EMAIL);
  await desk.goto("/moderation/signalements");
  await expect(desk.getByRole("list", { name: moderation.reports.title })).toBeVisible();
  await accessible(desk);
  await desk.goto(`/moderation/signalement/${reference}`);
  await expect(desk.getByText(onPage(NOTICE))).toHaveCount(0);
  await desk.getByRole("button", { name: moderation.report.read }).click();
  const sender = desk.getByRole("region", { name: moderation.report.sender });
  await expect(sender).toContainText(NOTICE);
  await expect(sender).toContainText(moderation.report.name(NOTIFIER_NAME));
  await expect(sender).not.toContainText(notifier);
  await accessible(desk);
  await reasons(desk, FACTS);
  await desk.getByRole("button", { name: moderation.report.hide }).click();
  await expect(desk.getByText(onPage(moderation.report.hidden))).toBeVisible();
  expect(await lastSubject(request, notifier)).toBe(
    `Suite donnée à votre signalement (référence ${reference})`,
  );

  // The contributor reads that their words are hidden, then appeals.
  await page.goto(contribution);
  const status = page.getByRole("main").getByRole("status").first();
  await expect(status).toContainText(onPage(fr.contribution.moderated.hidden));
  const contest = page.getByRole("region", { name: fr.contribution.appeal.title });
  await contest.getByRole("textbox", { name: fr.contribution.appeal.label }).fill(WHY);
  await contest.getByRole("button", { name: fr.contribution.appeal.send }).click();
  await expect(status).toContainText(onPage(fr.contribution.appeal.waiting));
  await accessible(page);

  // The moderator answers the appeal from the desk: the statement is public again.
  await desk.goto("/moderation");
  const appeals = desk.getByRole("list", { name: moderation.appeals.title });
  const appealed = appeals.locator(":scope > li").filter({ hasText: QUOTED });
  await appealed.last().getByRole("link").click();
  await desk.waitForURL(/\/moderation\/recours\/[0-9a-f-]{36}$/);
  await expect(
    desk.getByRole("region", { name: moderation.statementAppeal.explanation }),
  ).toContainText(WHY);
  await reasons(desk, RESTORED);
  await desk.getByRole("button", { name: moderation.statementAppeal.reverse }).click();
  await desk.getByRole("link", { name: moderation.statementAppeal.seeStatement }).click();
  await desk.waitForURL(statement);
  await expect(desk.getByRole("main")).toContainText(onPage(QUOTED));
  expect(watched).toEqual([]);
  await desking.close();

  // The reader is told the report was answered again; the contributor, their appeal.
  expect(await lastSubject(request, notifier)).toBe(
    `Suite donnée à votre signalement (référence ${reference})`,
  );
  await page.reload();
  await expect(status).toContainText(fr.contribution.statuses.published);
  await expect(
    page.getByRole("region", { name: fr.contribution.appeal.yours.title }),
  ).toContainText(onPage(fr.contribution.appeal.yours.statuses.reversed));
  expect(found).toEqual([]);
});
