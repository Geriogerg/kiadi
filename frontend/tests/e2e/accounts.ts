import { expect, type APIRequestContext, type Page } from "@playwright/test";
import { fr } from "../../src/i18n/fr";
import { onPage } from "./support";

// Accounts in the end-to-end tests (roadmap S19, ADR-0032): the test API
// (backend/tests/e2e_server.py) keeps the mails it is given and sends none: a test reads its
// link at GET /__e2e/outbox, as a person reads their mail. Each test makes an address and a
// handle of its own: the database outlives a run.
export const API = "http://127.0.0.1:8010";
export const WEB = "http://127.0.0.1:3010";
const LINK = new RegExp(`^${WEB.replace(/\./g, "\\.")}/connexion/lien#[A-Za-z0-9_-]{43}$`);
let made = 0;

export type Newcomer = { email: string; handle: string };

export function newcomer(): Newcomer {
  made += 1;
  const handle = `e2e-${Date.now().toString(36)}-${made}`;
  return { email: `${handle}@example.org`, handle };
}

/** The link of the last mail sent to this address, once a new one has left. */
export async function mailedLink(
  request: APIRequestContext,
  to: string,
  previous = "",
): Promise<string> {
  let link = "";
  await expect
    .poll(async () => {
      const response = await request.get(`${API}/__e2e/outbox`, { params: { to } });
      link = response.ok() ? (((await response.json()) as { link: string | null }).link ?? "") : "";
      return link !== previous && LINK.test(link);
    })
    .toBe(true);
  return link;
}

/** The navigation of the header, where the account is named. */
export function header(page: Page) {
  return page.getByRole("navigation", { name: fr.nav.label });
}

export async function signUp(
  page: Page,
  request: APIRequestContext,
  who: Newcomer,
): Promise<string> {
  await page.goto("/inscription");
  await page.getByRole("textbox", { name: fr.account.emailLabel }).fill(who.email);
  await page.getByRole("textbox", { name: fr.account.signUp.handleLabel }).fill(who.handle);
  await page.getByRole("checkbox", { name: fr.account.signUp.terms }).check();
  await page.getByRole("button", { name: fr.account.signUp.submit }).click();
  await expect(page.getByRole("main").getByRole("status")).toHaveText(onPage(fr.account.sent(15)));
  return mailedLink(request, who.email);
}

/** Open a mailed link as its reader does: the page, then its button. */
export async function open(page: Page, link: string): Promise<void> {
  await page.goto(link);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(fr.account.link.title);
  await page.getByRole("button", { name: fr.account.link.submit }).click();
  await page.waitForURL(`${WEB}/compte`);
}

/** Sign in with an address that has an account, from the sign-in page and its mailed link. */
export async function signIn(page: Page, request: APIRequestContext, email: string): Promise<void> {
  const before = await request.get(`${API}/__e2e/outbox`, { params: { to: email } });
  const previous = before.ok()
    ? (((await before.json()) as { link: string | null }).link ?? "")
    : "";
  await page.goto("/connexion");
  await page.getByRole("textbox", { name: fr.account.emailLabel }).fill(email);
  await page.getByRole("button", { name: fr.account.login.submit }).click();
  await expect(page.getByRole("main").getByRole("status")).toHaveText(onPage(fr.account.sent(15)));
  await open(page, await mailedLink(request, email, previous));
}
