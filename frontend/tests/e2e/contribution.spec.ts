import AxeBuilder from "@axe-core/playwright";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { fr } from "../../src/i18n/fr";
import { API, newcomer, open, signUp, type Newcomer } from "./accounts";
import { breaches, onPage, WCAG } from "./support";

// Contributions (roadmap S24): a statement proposed in the three steps of /contribuer, its
// checks followed on its page, its publication on the contributor's profile. The test API
// (backend/tests/e2e_server.py) serves two pages of a fictional newspaper: under /e2e/cite/<any>
// an article that quotes QUOTED between quotation marks, under /e2e/resume/<any> one that has
// UNQUOTED outside them. POST /__e2e/work runs the worker of the checks once. Each proposal
// gets an address of its own: the same words on a new source are never a duplicate.
const PAGES = "https://www.journal-fictif.fr/e2e/";
const QUOTED = "Nous rouvrirons la ligne de train du village avant la fin de l'année prochaine.";
const UNQUOTED = "Les petites pensions suivront les prix chaque année, sans aucune exception.";
const CONTRIBUTION = /\/compte\/contributions\/[0-9a-f-]{36}$/;
const { wizard, statuses } = fr.contribution;
let made = 0;

function address(page: "cite" | "resume"): string {
  made += 1;
  return `${PAGES}${page}/${Date.now().toString(36)}-${made}`;
}

async function signedUp(page: Page, request: APIRequestContext): Promise<Newcomer> {
  const who = newcomer();
  await open(page, await signUp(page, request, who));
  return who;
}

/** The worker of the checks, once: as `make worker` would, at the moment the test chooses. */
async function work(request: APIRequestContext): Promise<void> {
  const response = await request.post(`${API}/__e2e/work`);
  expect(response.ok()).toBe(true);
}

/** The three steps for the words of "Personne A" on a page of the newspaper, then send. */
async function propose(page: Page, url: string, words: string): Promise<void> {
  await page.goto("/contribuer");
  await expect(page.getByRole("heading", { level: 2 })).toHaveText(wizard.steps.source);
  await page.getByRole("textbox", { name: wizard.urlLabel }).fill(url);
  await page.getByRole("combobox", { name: wizard.kindLabel }).selectOption("press_article");
  await page.getByRole("button", { name: wizard.next }).click();
  await expect(page.getByRole("heading", { level: 2 })).toHaveText(wizard.steps.words);
  await page.getByRole("textbox", { name: wizard.textLabel }).fill(words);
  await page.getByRole("button", { name: wizard.next }).click();
  await expect(page.getByRole("heading", { level: 2 })).toHaveText(wizard.steps.person);
  await page.getByRole("combobox", { name: wizard.personLabel }).fill("personne");
  await page.getByRole("option", { name: /^Personne A/ }).click();
  await expect(page.getByRole("region", { name: wizard.summary })).toContainText(words);
  await page.getByRole("button", { name: wizard.submit }).click();
}

async function accessible(page: Page): Promise<void> {
  const results = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(results.violations).toEqual([]);
}

test("a valid contribution goes through the wizard to awaiting review", async ({
  page,
  request,
}) => {
  const found = await breaches(page);
  await signedUp(page, request);

  await propose(page, address("resume"), UNQUOTED);
  await page.waitForURL(CONTRIBUTION);
  const status = page.getByRole("main").getByRole("status");
  await expect(status).toContainText(statuses.submitted);
  await accessible(page);
  await work(request);

  // The page reads the contribution again while its checks run: no reload.
  await expect(status).toContainText(statuses.awaiting_review);
  await expect(
    page.getByText(onPage(fr.contribution.checks.codes.outside_quotation_marks)),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: fr.contribution.panel.withdraw })).toHaveCount(0);
  await accessible(page);
  expect(found).toEqual([]);
});

test("a refused proposal says why in plain words, at its field", async ({ page, request }) => {
  await signedUp(page, request);

  await propose(page, "https://intranet.local/compte-rendu", QUOTED);

  // Back on the step of the source, the address refused and the reason read with it.
  await expect(page.getByRole("heading", { level: 2 })).toHaveText(wizard.steps.source);
  const url = page.getByRole("textbox", { name: wizard.urlLabel });
  // In the page: the router of the site announces in an alert of its own.
  await expect(page.getByRole("main").getByRole("alert")).toHaveText(
    onPage(fr.contribution.refusals.not_public),
  );
  await expect(url).toHaveAttribute("aria-invalid", "true");
  await expect(url).toBeFocused();
  await accessible(page);
});

test("a published contribution appears on the contributor's profile", async ({ page, request }) => {
  const who = await signedUp(page, request);

  await propose(page, address("cite"), QUOTED);
  await page.waitForURL(CONTRIBUTION);
  await work(request);
  const status = page.getByRole("main").getByRole("status");
  await expect(status).toContainText(statuses.published);
  await page.getByRole("link", { name: fr.contribution.panel.published }).click();
  await expect(page.getByRole("main")).toContainText(onPage(QUOTED));
  // The handle leads to the profile (the header names the account too: "@handle, mon compte").
  const byline = page.getByRole("main").getByRole("link", { name: `@${who.handle}`, exact: true });
  await expect(byline).toBeVisible();

  await byline.click();
  await expect(page).toHaveURL(new RegExp(`/contributeur/${who.handle}$`));
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(`@${who.handle}`);
  await expect(page.getByText(fr.contributor.published(1))).toBeVisible();
  const statements = page.getByRole("region", { name: fr.contributor.statements });
  await expect(statements.getByRole("article")).toHaveCount(1);
  await expect(statements).toContainText(onPage(QUOTED));
  await accessible(page);

  // "Mes contributions" lists it, published.
  await page.goto("/compte/contributions");
  const mine = page.getByRole("list", { name: fr.contribution.mine.title });
  await expect(mine.getByRole("listitem")).toHaveCount(1);
  await expect(mine).toContainText(statuses.published);
  await accessible(page);
});
