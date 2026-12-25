import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { fr } from "../../src/i18n/fr";
import { column, HYPOTHESIS, onPage, openMore, search, WCAG } from "./support";

// The journey of a search (roadmap S12). The API and its fictional data: see ./support.

test("a search fills both columns and concludes", async ({ page }) => {
  await search(page, "Personne A");

  await expect(page.getByRole("heading", { level: 1 })).toHaveText(fr.result.title);
  await expect(page.getByText(onPage(fr.result.hypothesisQuoted(HYPOTHESIS)))).toBeVisible();
  await expect(page.getByRole("main").getByText("Personne A", { exact: true })).toBeVisible();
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

// The page of the form stays in the browser, hidden, while the result is read.
test("after a search, the form of the home page is ready for another one", async ({ page }) => {
  await search(page, "Personne A");

  await page
    .getByRole("navigation", { name: fr.nav.label })
    .getByRole("link", { name: fr.app.name })
    .click();
  await page.waitForURL(/:\d+\/$/);

  const submit = page.getByRole("button", { name: fr.search.submit });
  await expect(submit).toBeVisible();
  await expect(submit).toBeEnabled();
  await expect(page.getByRole("button", { name: fr.search.submitting })).toHaveCount(0);
});

// The page is sent built: a name typed while its script still loads must bring the list.
test("a name typed while the page loads brings the list of persons", async ({ page }) => {
  await page.route(/\/_next\/static\/chunks\/.*\.js$/, async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 3000));
    await route.continue();
  });
  await page.goto("/", { waitUntil: "commit" });

  await page.getByRole("combobox", { name: fr.search.personLabel }).fill("personne");

  await expect(page.getByRole("option", { name: "Personne B" })).toBeVisible();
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

// S32: the server of the MVP writes no summary (ADR-0030): the result has no summary block. The
// references of a summary to its passages are tested without a browser (summary-block.test.tsx).
test("a search shows no summary when the server writes none", async ({ page }) => {
  await search(page, "Personne A");

  await expect(page.getByText(onPage(fr.conclusion.majority.supports("75\u00a0%")))).toBeVisible();
  await expect(page.getByText(fr.stats.offTopic(5))).toBeVisible(); // the stream has ended
  await expect(page.getByRole("region", { name: fr.summary.title })).toHaveCount(0);
  await expect(page.getByText(fr.summary.pending)).toHaveCount(0);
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

  await openMore(card);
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
  await page.goto("/");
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
  await openMore(card);
  await card.getByRole("button", { name: fr.context.show }).click();
  await expect(card.getByRole("group", { name: fr.context.after })).toBeVisible();
  await card.getByRole("button", { name: fr.feedback.open }).click();
  await expect(card.getByRole("radiogroup")).toBeVisible();
  const result = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(result.violations.map((violation) => violation.id)).toEqual([]);
});

test("the form is usable from the keyboard alone", async ({ page }) => {
  await page.goto("/");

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
