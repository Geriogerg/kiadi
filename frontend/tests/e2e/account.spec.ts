import AxeBuilder from "@axe-core/playwright";
import { readFile } from "node:fs/promises";
import { expect, test, type Page } from "@playwright/test";
import { fr } from "../../src/i18n/fr";
import { API, header, mailedLink, newcomer, open, signUp, WEB } from "./accounts";
import { breaches, onPage, WCAG } from "./support";

// Accounts (roadmap S19, ADR-0032): signing up by a mailed link, signing in again, the data of
// an account, its deletion. The test API (backend/tests/e2e_server.py) keeps the mails it is
// given and sends none: a test reads its link at GET /__e2e/outbox, as a person reads their
// mail. Each test makes an address and a handle of its own: the database outlives a run.

async function signOut(page: Page): Promise<void> {
  await page.getByRole("button", { name: fr.account.page.logout }).click();
  await page.waitForURL(`${WEB}/`);
  await expect(header(page).getByRole("link", { name: fr.account.nav.signIn })).toBeVisible();
}

test("a newcomer signs up by the mailed link, and signs out", async ({ page, request }) => {
  const found = await breaches(page);
  const who = newcomer();

  const link = await signUp(page, request, who);
  await expect(page).toHaveTitle(`${fr.account.signUp.title} · ${fr.app.name}`);
  await expect(page.locator("meta[name=robots]")).toHaveAttribute("content", /noindex/);
  await open(page, link);

  // Chromium names no <dd> by its aria-labelledby: the values are read as the page shows them
  // (the unit tests check which term each one goes with).
  const details = page.getByRole("main").getByRole("definition");
  await expect(details.filter({ hasText: `@${who.handle}` })).toHaveCount(1);
  await expect(details.filter({ hasText: who.email })).toHaveCount(1);
  await expect(
    header(page).getByRole("link", { name: fr.account.nav.accountLabel(who.handle) }),
  ).toHaveAttribute("href", "/compte");
  // The session lives in a cookie the page's scripts cannot read, sent to the API alone.
  const [cookie, ...others] = await page.context().cookies(API);
  expect(others).toEqual([]);
  expect(cookie).toMatchObject({ name: "paroles_session", httpOnly: true, sameSite: "Lax" });
  const signedIn = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(signedIn.violations.map((violation) => violation.id)).toEqual([]);

  await signOut(page);
  expect(await page.context().cookies(API)).toEqual([]);

  // A link serves once.
  await page.goto(link);
  await page.getByRole("button", { name: fr.account.link.submit }).click();
  await expect(page.getByRole("main").getByRole("alert")).toHaveText(fr.account.link.gone);
  await expect(page.getByRole("link", { name: fr.account.link.askAgain })).toHaveAttribute(
    "href",
    "/connexion",
  );
  expect(found).toEqual([]);
});

test("a person signs in again, downloads their data and deletes their account", async ({
  page,
  request,
}) => {
  const who = newcomer();
  const first = await signUp(page, request, who);
  await open(page, first);
  await signOut(page);

  await header(page).getByRole("link", { name: fr.account.nav.signIn }).click();
  await page.waitForURL(`${WEB}/connexion`);
  await page.getByRole("textbox", { name: fr.account.emailLabel }).fill(who.email);
  await page.getByRole("button", { name: fr.account.login.submit }).click();
  await expect(page.getByRole("main").getByRole("status")).toHaveText(onPage(fr.account.sent(15)));
  const second = await mailedLink(request, who.email, first);
  await open(page, second);

  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: fr.account.page.export }).click(),
  ]);
  expect(download.suggestedFilename()).toBe(fr.account.page.exportFile);
  const exported = await readFile(await download.path(), "utf-8");
  expect(JSON.parse(exported)).toMatchObject({
    format: "paroles.account-export/1",
    account: { handle: who.handle, email: who.email },
  });
  // Never a token: neither of the links, nor of the session.
  for (const link of [first, second]) expect(exported).not.toContain(link.split("#")[1]);

  await page.getByRole("textbox", { name: fr.account.page.deletion.confirmLabel }).fill(who.handle);
  await page.getByRole("button", { name: fr.account.page.deletion.submit }).click();
  await expect(page.getByText(fr.account.page.deletion.done)).toBeVisible();
  await expect(header(page).getByRole("link", { name: fr.account.nav.signIn })).toBeVisible();
  expect(await page.context().cookies(API)).toEqual([]);

  await page.goto("/compte");
  await expect(page.getByText(fr.account.page.signedOut)).toBeVisible();
});

test("the account pages pass the accessibility checks", async ({ page }) => {
  for (const [path, title] of [
    ["/inscription", fr.account.signUp.title],
    ["/connexion", fr.account.login.title],
    ["/connexion/lien#jeton-de-test", fr.account.link.title],
    ["/compte", fr.account.page.title],
  ] as const) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(title);
    await expect(page.getByRole("main").locator("form, button, p").first()).toBeVisible();
    const report = await new AxeBuilder({ page }).withTags(WCAG).analyze();
    expect(
      report.violations.map((violation) => violation.id),
      path,
    ).toEqual([]);
  }
});

test.describe("without JavaScript", () => {
  test.use({ javaScriptEnabled: false });

  // The account pages are made in the browser: without a script they say so in a <noscript>
  // (read for what it holds: the browser of the test still hides it).
  test("the account pages say that they need it", async ({ page }) => {
    const notice = page.getByRole("main").locator("noscript");

    for (const [path, title] of [
      ["/inscription", fr.account.signUp.title],
      ["/connexion", fr.account.login.title],
      ["/connexion/lien#jeton-de-test", fr.account.link.title],
      ["/compte", fr.account.page.title],
    ] as const) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 })).toHaveText(title);
      await expect(page.getByRole("main").getByRole("button")).toHaveCount(0);
      expect(await notice.textContent(), path).toContain(fr.intake.noScript);
    }
  });
});
