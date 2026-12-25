import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { fr } from "../../src/i18n/fr";
import { breaches, search, WCAG } from "./support";

// The home page is the search (roadmap S36), and the directory lists who the site covers. The
// fictional sitting holds words of "Personne A" and "Personne B".

test("the home page leads to a profile, alone or through the directory", async ({ page }) => {
  await page.goto("/");
  const persons = page.getByRole("region", { name: fr.home.persons });
  await expect(persons.getByRole("link", { name: "Personne A" })).toBeVisible();

  await persons.getByRole("link", { name: /^Voir/ }).click();
  await page.waitForURL("**/personnes");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(fr.persons.title);
  await page.getByRole("link", { name: "Personne B" }).click();

  await page.waitForURL(/\/personne\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Personne B");
});

test("a link to the former search page arrives home, with its person chosen", async ({
  page,
  request,
}) => {
  const found = await request.get("http://127.0.0.1:8010/v1/persons?q=personne");
  const { persons } = (await found.json()) as { persons: { id: string; display_name: string }[] };
  const id = persons.find((person) => person.display_name === "Personne B")!.id;

  await page.goto(`/recherche?personne=${id}`);

  await expect(page).toHaveURL(new RegExp(`:\\d+/\\?personne=${id}$`));
  await expect(page.getByRole("combobox", { name: fr.search.personLabel })).toHaveValue(
    "Personne B",
  );
});

// Next keeps the pages left, hidden: the form must not come back with the person of before.
test("a search asked from a profile is about that person, not the last one", async ({ page }) => {
  await search(page, "Personne A");
  await page.getByRole("link", { name: fr.nav.persons }).click();
  await page.getByRole("link", { name: "Personne B" }).click();
  await page.getByRole("link", { name: fr.profile.search }).click();

  await page.waitForURL(/\?personne=/);
  await expect(page.getByRole("combobox", { name: fr.search.personLabel })).toHaveValue(
    "Personne B",
  );
});

test("the font of the site is served by the site and breaks no policy", async ({ page }) => {
  const found = await breaches(page);
  const fonts: string[] = [];
  page.on("request", (request) => {
    if (request.resourceType() === "font") fonts.push(new URL(request.url()).origin);
  });
  await page.goto("/");
  await page.evaluate(() => document.fonts.ready);

  expect(fonts).toEqual([new URL(page.url()).origin]);
  const title = page.getByRole("heading", { level: 1 });
  expect(await title.evaluate((node) => getComputedStyle(node).fontFamily)).toMatch(/newsreader/i);
  expect(found).toEqual([]);
});

for (const scheme of ["light", "dark"] as const) {
  test(`the home page and the directory have no accessibility violation, ${scheme}`, async ({
    page,
  }) => {
    await page.emulateMedia({ colorScheme: scheme });
    for (const path of ["/", "/personnes"]) {
      await page.goto(path);
      await expect(page.getByRole("link", { name: "Personne A" })).toBeVisible();
      const report = await new AxeBuilder({ page }).withTags(WCAG).analyze();
      expect(
        report.violations.map((violation) => violation.id),
        path,
      ).toEqual([]);
    }
  });
}

test.describe("without JavaScript", () => {
  test.use({ javaScriptEnabled: false });

  test("the directory is whole", async ({ page }) => {
    await page.goto("/personnes");
    await expect(page.getByRole("link", { name: "Personne A" })).toBeVisible();
  });
});
