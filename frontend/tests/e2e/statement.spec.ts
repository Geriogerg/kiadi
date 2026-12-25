import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { fr } from "../../src/i18n/fr";
import { column, onPage, openMore, search, WCAG } from "./support";

// The traceability pages (roadmap S13). In the test API, the first statement of the sitting
// was corrected once and its source has an archived copy (backend/tests/e2e_server.py).
const SOURCE = "https://exemple.example/seance/1";
const ARCHIVE = `https://web.archive.org/web/20261207090000/${SOURCE}`;

/** From a search result to the page of the statement of its best passage: one click. */
async function openFirstStatement(page: Page): Promise<void> {
  await search(page, "Personne A");
  const first = column(page, fr.columns.supports).getByRole("article").first();
  await openMore(first);
  await first.getByRole("link", { name: fr.passage.statementLink }).click();
  await page.waitForURL(/\/parole\/[0-9a-f-]{36}#passage-[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    fr.statement.heading("Personne A"),
  );
}

/**
 * The words of the statement. The result page one came from stays in the document, hidden, with
 * its own quotations: only what is visible counts.
 */
function words(page: Page) {
  return page.locator("blockquote:visible");
}

test("from a passage, the source and the archive are two clicks away", async ({ page }) => {
  await openFirstStatement(page);

  // Second click: either link leaves the site, so only its address is checked.
  const source = page.getByRole("region", { name: fr.statement.sourceTitle });
  await expect(source.getByRole("link", { name: fr.statement.sourceLink })).toHaveAttribute(
    "href",
    SOURCE,
  );
  const archives = page.getByRole("region", { name: fr.statement.archivesTitle });
  await expect(archives.getByRole("link")).toHaveText(
    onPage(fr.statement.archive("7 décembre 2026")),
  );
  await expect(archives.getByRole("link")).toHaveAttribute("href", ARCHIVE);
  // The passage the result linked to is marked and in view; the words stay in their language.
  const target = words(page).locator("[aria-current='true']");
  await expect(target).toContainText("départ à la retraite");
  await expect(target).toBeInViewport();
  await expect(words(page)).toHaveAttribute("lang", "fr");
  await expect(page).toHaveTitle(`${fr.statement.title} · ${fr.app.name}`);
  await expect(page.locator("meta[name=robots]")).toHaveAttribute("content", /noindex/);
});

test("the history shows each version with its reason and what changed", async ({ page }) => {
  await openFirstStatement(page);

  const versions = page
    .getByRole("region", { name: fr.statement.historyTitle })
    .getByRole("listitem");
  await expect(versions).toHaveCount(2);
  const [corrected, created] = [versions.nth(0), versions.nth(1)];
  await expect(corrected).toContainText(onPage(fr.history.version(2)));
  await expect(corrected).toContainText(fr.history.changed);
  await expect(corrected).toContainText("nombre corrigé d'après le compte rendu (jeu de test)");
  await expect(corrected).toContainText(fr.history.author.bot("bot:exemple"));
  await expect(corrected.locator("del")).toContainText("quinze");
  await expect(corrected.locator("ins")).toContainText("vingt");
  await expect(created).toContainText(onPage(fr.history.version(1)));
  await expect(created).toContainText(fr.history.created);
  await expect(created.locator("q")).toHaveText("test");
  // The page shows the corrected words.
  await expect(words(page)).toContainText("dans les vingt prochaines années");
});

test("the methodology shows its document, the method in use and the formula", async ({ page }) => {
  await search(page, "Personne A");
  const shown = page.locator("code").filter({ hasText: /^[0-9a-f]{12}$/ });
  const version = (await shown.first().textContent()) ?? "";
  expect(version).toMatch(/^[0-9a-f]{12}$/);
  await page.getByRole("link", { name: fr.conclusion.formulaLink }).click();

  await page.waitForURL(/\/methodologie#conclusion$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(fr.methodology.title);
  await expect(page.locator("h2#conclusion")).toBeInViewport();
  const live = page.getByRole("region", { name: fr.methodology.live.title });
  // The method of the search just made is the one in use.
  await expect(live.getByText(version, { exact: true })).toBeVisible();
  await expect(live.getByText("test/hashing@1")).toBeVisible();
});

test("a statement that does not exist says so", async ({ page }) => {
  await page.goto("/parole/00000000-0000-4000-8000-000000000000");

  await expect(page.getByRole("alert").filter({ hasText: fr.statement.notFound })).toBeVisible();
  await expect(
    page.getByRole("main").getByRole("link", { name: fr.statement.backToSearch }),
  ).toBeVisible();
  await expect(page).toHaveTitle(`${fr.statement.title} · ${fr.app.name}`);
});

test("the statement and methodology pages have no accessibility violation", async ({ page }) => {
  await openFirstStatement(page);
  await expect(
    page.getByRole("region", { name: fr.statement.historyTitle }).getByRole("listitem"),
  ).toHaveCount(2);
  const statement = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(statement.violations.map((violation) => violation.id)).toEqual([]);

  await page.goto("/methodologie");
  await expect(
    page.getByRole("region", { name: fr.methodology.live.title }).getByText("test/hashing@1"),
  ).toBeVisible();
  const methodology = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(methodology.violations.map((violation) => violation.id)).toEqual([]);

  await page.goto("/droit-de-reponse");
  const reply = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(reply.violations.map((violation) => violation.id)).toEqual([]);
});
