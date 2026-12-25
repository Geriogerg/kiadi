import { expect, test, type Page } from "@playwright/test";

// On a small phone, no page is wider than the screen (roadmap S36, WCAG 1.4.10).
test.use({ viewport: { width: 360, height: 740 } });

async function overflow(page: Page): Promise<number> {
  return page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
}

test("the home page and the directory fit a phone", async ({ page }) => {
  for (const path of ["/", "/personnes"]) {
    await page.goto(path);
    await expect(page.getByRole("link", { name: "Personne A" })).toBeVisible();
    expect(await overflow(page), path).toBeLessThanOrEqual(0);
  }
});
