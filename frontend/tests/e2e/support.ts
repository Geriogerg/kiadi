import { expect, type Locator, type Page } from "@playwright/test";
import { fr } from "../../src/i18n/fr";

// Shared by the end-to-end tests: they run in a real browser against the API of
// backend/tests/e2e_server.py (the fictional sitting of backend/tests/fixtures/search, a
// scripted classifier, no summary as in the MVP). "Personne A" has passages of every label;
// every passage of "Personne B" is "pour".
export const HYPOTHESIS = "Il faut repousser l'âge de départ à la retraite";
export const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

/** Text as the page shows it: a non-breaking space reads as a space. */
export function onPage(text: string): RegExp {
  const escaped = text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/\s+/g, "\\s+");
  return new RegExp(escaped);
}

export async function search(page: Page, person: string, hypothesis = HYPOTHESIS): Promise<void> {
  await page.goto("/");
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

export function column(page: Page, name: string) {
  return page.getByRole("region", { name, exact: true });
}

/** Press "Plus" on the card of a passage: its actions and its details (S36). */
export async function openMore(card: Locator): Promise<void> {
  await card.getByRole("button", { name: /^Plus/ }).click();
}

/** How much wider than the screen the page is. */
export async function overflow(page: Page): Promise<number> {
  return page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
}

/** Every breach of the content security policy the browser reports, on every page visited. */
export async function breaches(page: Page): Promise<string[]> {
  const found: string[] = [];
  await page.exposeFunction("reportBreach", (breach: string) => found.push(breach));
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (event) => {
      const report = (window as unknown as { reportBreach: (breach: string) => void }).reportBreach;
      report(`${event.violatedDirective} ${event.blockedURI} on ${document.location.pathname}`);
    });
  });
  page.on("console", (message) => {
    if (message.text().includes("Content Security Policy")) found.push(message.text());
  });
  return found;
}
