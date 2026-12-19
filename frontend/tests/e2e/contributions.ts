import AxeBuilder from "@axe-core/playwright";
import { expect, type APIRequestContext, type Page } from "@playwright/test";
import { fr } from "../../src/i18n/fr";
import { API, newcomer, open, signUp, type Newcomer } from "./accounts";
import { WCAG } from "./support";

// Contributions (roadmap S24): a statement proposed in the three steps of /contribuer, its
// checks followed on its page, its publication on the contributor's profile. The test API
// (backend/tests/e2e_server.py) serves two pages of a fictional newspaper: under /e2e/cite/<any>
// an article that quotes QUOTED between quotation marks, under /e2e/resume/<any> one that has
// UNQUOTED outside them. POST /__e2e/work runs the worker of the checks once. Each proposal
// gets an address of its own: the same words on a new source are never a duplicate.
export const PAGES = "https://www.journal-fictif.fr/e2e/";
export const QUOTED =
  "Nous rouvrirons la ligne de train du village avant la fin de l'année prochaine.";
export const UNQUOTED =
  "Les petites pensions suivront les prix chaque année, sans aucune exception.";
export const CONTRIBUTION = /\/compte\/contributions\/[0-9a-f-]{36}$/;
const { wizard } = fr.contribution;
let made = 0;

export function address(page: "cite" | "resume"): string {
  made += 1;
  return `${PAGES}${page}/${Date.now().toString(36)}-${made}`;
}

export async function signedUp(page: Page, request: APIRequestContext): Promise<Newcomer> {
  const who = newcomer();
  await open(page, await signUp(page, request, who));
  return who;
}

/** The worker of the checks, once: as `make worker` would, at the moment the test chooses. */
export async function work(request: APIRequestContext): Promise<void> {
  const response = await request.post(`${API}/__e2e/work`);
  expect(response.ok()).toBe(true);
}

/** The three steps for the words of "Personne A" on a page of the newspaper, then send. */
export async function propose(page: Page, url: string, words: string): Promise<void> {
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

export async function accessible(page: Page): Promise<void> {
  const results = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(results.violations).toEqual([]);
}
