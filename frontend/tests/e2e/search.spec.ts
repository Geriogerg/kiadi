import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { fr } from "../../src/i18n/fr";

// The journey of a search, in a real browser, against the API of backend/tests/e2e_server.py:
// the fictional sitting of backend/tests/fixtures/search, a scripted classifier and summary.
// "Personne A" has passages of every label; every passage of "Personne B" is "pour".
const HYPOTHESIS = "Il faut repousser l'âge de départ à la retraite";
const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

/** Text as the page shows it: a non-breaking space reads as a space. */
function onPage(text: string): RegExp {
  const escaped = text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/\s+/g, "\\s+");
  return new RegExp(escaped);
}

async function search(page: Page, person: string, hypothesis = HYPOTHESIS): Promise<void> {
  await page.goto("/recherche");
  const field = page.getByRole("combobox", { name: fr.search.personLabel });
  await field.fill("personne");
  await page.getByRole("option", { name: person }).click();
  await expect(field).toHaveValue(person);
  await page.getByRole("textbox", { name: fr.search.hypothesisLabel }).fill(hypothesis);
  await page.getByRole("button", { name: fr.search.submit }).click();
  await page.waitForURL(/\/recherche\/[0-9a-f-]{36}$/);
  // The stream ran to its end.
  await expect(page.getByRole("heading", { name: fr.stats.title })).toBeVisible();
  await expect(page.getByText(fr.stats.examined(20), { exact: true })).toBeVisible();
}

function column(page: Page, name: string) {
  return page.getByRole("region", { name, exact: true });
}

test("a search fills both columns and concludes", async ({ page }) => {
  await search(page, "Personne A");

  await expect(page.getByRole("heading", { level: 1 })).toHaveText(fr.result.title);
  await expect(page.getByText(onPage(fr.result.hypothesisQuoted(HYPOTHESIS)))).toBeVisible();
  await expect(page.getByText("Personne A", { exact: true })).toBeVisible();
  await expect(column(page, fr.columns.supports).getByRole("article")).toHaveCount(9);
  await expect(column(page, fr.columns.contradicts).getByRole("article")).toHaveCount(3);
  await expect(column(page, fr.columns.nuanced).getByRole("article")).toHaveCount(3);
  // Computed by the API from the labels: 9 passages for, 3 against.
  await expect(page.getByText(onPage(fr.conclusion.majority.supports("75\u00a0%")))).toBeVisible();
  await expect(page.getByText(fr.conclusion.share(9, 12))).toBeVisible();
  await expect(page.getByText(fr.stats.offTopic(5))).toBeVisible();
  // The best passage of the search: its evidence is highlighted, its source is linked.
  const first = column(page, fr.columns.supports).getByRole("article").first();
  await expect(first.getByRole("heading")).toHaveText(onPage(fr.passage.heading(1)));
  await expect(first.locator("mark")).toContainText("départ à la retraite");
  await expect(first.getByRole("link", { name: /exemple\.example/ })).toHaveAttribute(
    "href",
    "https://exemple.example/seance/1",
  );
  // The method banner is on every page.
  await expect(page.getByRole("note", { name: fr.banner.label })).toBeVisible();
});

test("the two columns have the same width, even when one is empty", async ({ page }) => {
  await search(page, "Personne B", "Il faut baisser les frais bancaires");

  const supports = column(page, fr.columns.supports);
  const contradicts = column(page, fr.columns.contradicts);
  await expect(supports.getByRole("article").first()).toBeVisible();
  await expect(contradicts.getByText(fr.columns.empty)).toBeVisible();
  await expect(contradicts.getByRole("article")).toHaveCount(0);
  const [left, right] = [await supports.boundingBox(), await contradicts.boundingBox()];
  expect(left).not.toBeNull();
  expect(right).not.toBeNull();
  expect(Math.abs(left!.width - right!.width)).toBeLessThanOrEqual(1);
  expect(right!.x).toBeGreaterThan(left!.x); // side by side
  expect(Math.abs(left!.y - right!.y)).toBeLessThanOrEqual(1);
});

test("a summary reference leads to the cited passage", async ({ page }) => {
  await search(page, "Personne A");

  const summary = page.getByRole("region", { name: fr.summary.title });
  const reference = summary.getByRole("link").first();
  const target = (await reference.getAttribute("href"))!.slice(1);
  expect(target).toMatch(/^passage-[0-9a-f-]{36}$/);
  await reference.click();

  const cited = page.locator(`[id="${target}"]`);
  await expect(cited).toBeFocused();
  await expect(cited).toBeInViewport();
  await expect(cited.getByRole("heading")).toHaveText(
    (await reference.getAttribute("aria-label"))!,
  );
  expect(new URL(page.url()).hash).toBe(`#${target}`);
});

test("a share link shows the same result and is not indexable", async ({ page, context }) => {
  await search(page, "Personne A");
  const link = page.url();

  const shared = await context.newPage();
  const streams: string[] = [];
  shared.on("request", (request) => {
    if (request.url().endsWith("/stream")) streams.push(request.url());
  });
  await shared.goto(link);

  await expect(
    shared.getByText(onPage(fr.conclusion.majority.supports("75\u00a0%"))),
  ).toBeVisible();
  await expect(shared.getByText(onPage(fr.result.hypothesisQuoted(HYPOTHESIS)))).toBeVisible();
  await expect(column(shared, fr.columns.supports).getByRole("article")).toHaveCount(9);
  expect(streams).toEqual([]); // everything is stored: nothing is classified again
  // The title never holds the hypothesis, and no search engine may index the page.
  await expect(shared).toHaveTitle(`${fr.result.title} · ${fr.app.name}`);
  await expect(shared.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/);
});

test("the context of a passage and feedback on its label", async ({ page }) => {
  await search(page, "Personne A");
  const card = column(page, fr.columns.contradicts).getByRole("article").first();

  await card.getByRole("button", { name: fr.context.show }).click();
  await expect(card.getByRole("group", { name: fr.context.before })).toBeVisible();

  await card.getByRole("button", { name: fr.feedback.open }).click();
  await expect(card.getByRole("radio")).toHaveCount(3); // every label but its own
  await card.getByRole("radio", { name: fr.feedback.labels.off_topic }).check();
  await card
    .getByRole("textbox", { name: fr.feedback.commentLabel })
    .fill("Ce passage parle d'un autre sujet.");
  await card.getByRole("button", { name: fr.feedback.submit }).click();

  await expect(card.getByRole("status")).toHaveText(fr.feedback.sent);
});

test("the search and result pages have no accessibility violation", async ({ page }) => {
  await page.goto("/recherche");
  const form = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(form.violations.map((violation) => violation.id)).toEqual([]);

  // With the list of persons open.
  await page.getByRole("combobox", { name: fr.search.personLabel }).fill("personne");
  await expect(page.getByRole("option").first()).toBeVisible();
  const listed = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(listed.violations.map((violation) => violation.id)).toEqual([]);

  await search(page, "Personne A");
  // The first passage of the sitting: nothing was said before it, something after.
  const card = column(page, fr.columns.supports).getByRole("article").first();
  await card.getByRole("button", { name: fr.context.show }).click();
  await expect(card.getByRole("group", { name: fr.context.after })).toBeVisible();
  await card.getByRole("button", { name: fr.feedback.open }).click();
  await expect(card.getByRole("radiogroup")).toBeVisible();
  const result = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(result.violations.map((violation) => violation.id)).toEqual([]);
});

test("the form is usable from the keyboard alone", async ({ page }) => {
  await page.goto("/recherche");

  await page.getByRole("combobox", { name: fr.search.personLabel }).focus();
  await page.keyboard.type("personne");
  await expect(page.getByRole("option")).toHaveCount(2);
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("combobox", { name: fr.search.personLabel })).toHaveValue(
    "Personne B",
  );
  await page.keyboard.press("Tab");
  await page.keyboard.type("Il faut baisser les frais bancaires");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");

  await page.waitForURL(/\/recherche\/[0-9a-f-]{36}$/);
  await expect(page.getByText(fr.stats.examined(20), { exact: true })).toBeVisible();
});
