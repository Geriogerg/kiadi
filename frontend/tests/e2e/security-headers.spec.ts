import { expect, test, type Page } from "@playwright/test";
import { fr } from "../../src/i18n/fr";
import { column, search } from "./support";

// The security headers of the pages (roadmap S16, ADR-0028), as the built app sends them, and
// the proof that the app runs under its own content security policy: a policy the pages break
// would leave them blank, or their forms dead.
const API = "http://127.0.0.1:8010";
const PAGES = ["/", "/recherche", "/methodologie", "/confidentialite", "/signaler"];

test("every page comes with its security headers", async ({ page }) => {
  for (const path of [...PAGES, "/une-page-qui-n-existe-pas"]) {
    const response = await page.goto(path);
    const headers = response!.headers();
    const policy = headers["content-security-policy"] ?? "";

    expect(policy, path).toContain("default-src 'self'");
    expect(policy, path).toContain(`connect-src 'self' ${API}`);
    expect(policy, path).toContain("frame-ancestors 'none'");
    expect(policy, path).toContain("object-src 'none'");
    expect(headers["x-content-type-options"], path).toBe("nosniff");
    expect(headers["x-frame-options"], path).toBe("DENY");
    expect(headers["referrer-policy"], path).toBe("strict-origin-when-cross-origin");
    expect(headers["permissions-policy"], path).toContain("camera=()");
  }
});

/** Every breach of the policy the browser reports, on every page the test visits. */
async function breaches(page: Page): Promise<string[]> {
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

test("no page breaks its own content security policy", async ({ page }) => {
  const found = await breaches(page);

  // A search and its stream (the browser calls the API), then the page of a statement.
  await search(page, "Personne A");
  const first = column(page, fr.columns.supports).getByRole("article").first();
  await first.getByRole("link", { name: fr.passage.statementLink }).click();
  await page.waitForURL(/\/parole\/[0-9a-f-]{36}/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    fr.statement.heading("Personne A"),
  );
  // The profile of the person, rendered by the server, and the static pages.
  await page.getByRole("link", { name: "Personne A" }).first().click();
  await page.waitForURL(/\/personne\/[0-9a-f-]{36}/);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  for (const path of PAGES) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  }

  expect(found).toEqual([]);
});
