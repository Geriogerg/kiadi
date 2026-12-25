import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { fr } from "../../src/i18n/fr";
import { column, onPage, openMore, overflow, search, WCAG } from "./support";

// The reader pages on a small phone and on a wide screen (roadmap S36). On a phone no page is
// wider than the screen (WCAG 1.4.10), and a result shows one side at a time.
const PHONE = { width: 360, height: 740 };
const WIDE = { width: 1200, height: 900 };

async function violations(page: Page): Promise<string[]> {
  const report = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  return report.violations.map((violation) => violation.id);
}

/** From a result to the statement of its best passage, then to the person's profile. */
async function toStatement(page: Page): Promise<void> {
  const first = column(page, fr.columns.supports).getByRole("article").first();
  await openMore(first);
  await first.getByRole("link", { name: fr.passage.statementLink }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    fr.statement.heading("Personne A"),
  );
}

async function toProfile(page: Page): Promise<void> {
  await page.getByRole("heading", { level: 1 }).getByRole("link", { name: "Personne A" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Personne A");
}

test("the home page and the directory fit a phone", async ({ page }) => {
  await page.setViewportSize(PHONE);
  for (const path of ["/", "/personnes"]) {
    await page.goto(path);
    await expect(page.getByRole("link", { name: "Personne A" })).toBeVisible();
    expect(await overflow(page), path).toBeLessThanOrEqual(0);
  }
});

test("a result shows one side at a time on a phone, both on a wide screen", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await search(page, "Personne A");
  const [supports, contradicts] = [
    column(page, fr.columns.supports),
    column(page, fr.columns.contradicts),
  ];
  const other = page.getByRole("button", { name: fr.columns.side(fr.columns.contradicts, 3) });

  await expect(supports.getByRole("article")).toHaveCount(9);
  await expect(contradicts).toHaveCount(0); // hidden, so out of the accessibility tree too
  await other.focus();
  await page.keyboard.press("Enter");
  await expect(contradicts.getByRole("article")).toHaveCount(3);
  await expect(supports).toHaveCount(0);
  expect(await overflow(page)).toBeLessThanOrEqual(0);

  await page.setViewportSize(WIDE);
  await expect(supports).toBeVisible();
  await expect(contradicts).toBeVisible();
  await expect(other).toBeHidden();
});

test("the statement and the profile put side by side what a wide screen can hold", async ({
  page,
}) => {
  await page.setViewportSize(WIDE);
  await search(page, "Personne A");
  await toStatement(page);
  const words = (await page.locator("blockquote:visible").boundingBox())!;
  const source = page.getByRole("region", { name: fr.statement.sourceTitle, exact: true });
  expect((await source.boundingBox())!.x).toBeGreaterThan(words.x + words.width);

  await toProfile(page);
  const topics = page.getByRole("region", { name: fr.profile.topics.title });
  const timeline = page.getByRole("region", { name: fr.profile.timeline.title });
  const beside = (await topics.boundingBox())!;
  expect((await timeline.boundingBox())!.x).toBeGreaterThan(beside.x + beside.width);
});

for (const scheme of ["light", "dark"] as const) {
  test(`the reader pages fit a phone and stay accessible, ${scheme}`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await page.setViewportSize(PHONE);
    await search(page, "Personne A");
    await expect(
      page.getByText(onPage(fr.conclusion.majority.supports("75\u00a0%"))),
    ).toBeVisible();
    expect(await violations(page)).toEqual([]);

    await toStatement(page);
    expect(await overflow(page), "statement").toBeLessThanOrEqual(0);
    expect(await violations(page)).toEqual([]);

    await toProfile(page);
    expect(await overflow(page), "profile").toBeLessThanOrEqual(0);
    expect(await violations(page)).toEqual([]);
  });
}
