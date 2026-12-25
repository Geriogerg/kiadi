import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { fr } from "../../src/i18n/fr";
import { column, onPage, openMore, search, WCAG } from "./support";

// Reports, right of reply and legal pages (roadmap S15). In the test API
// (backend/tests/e2e_server.py), addresses are encrypted with a key made at start, the mailer
// sends nothing, and one reply is published on the first statement of the sitting.
const REFERENCE = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
const PUBLISHED_REPLY = "Ce propos portait sur le calendrier de la réforme, pas sur son principe.";
// Who publishes the site, given to the build by playwright.config.ts: a fictional name.
const PUBLISHER = "Association Exemple (jeu de test)";
const DRAFT = "Projet de texte, à relire par un juriste avant la mise en ligne.";
const LEGAL_PAGES = ["mentions-legales", "confidentialite", "cgu", "contact-dsa"] as const;

/** From a search result to the page of the statement of its best passage. */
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

/** The receipt of a form that was sent: its reference, as the API gave it. */
async function expectReference(page: Page): Promise<void> {
  const receipt = page.getByRole("status").filter({ hasText: fr.intake.reference });
  await expect(receipt.locator("code")).toHaveText(REFERENCE);
}

test("a reader reports a passage and gets a reference", async ({ page }) => {
  await search(page, "Personne A");
  const first = column(page, fr.columns.supports).getByRole("article").first();
  await openMore(first);
  await first.getByRole("link", { name: fr.passage.reportLabel(1) }).click();
  await page.waitForURL(/\/signaler\?passage=[0-9a-f-]{36}$/);

  await expect(page.getByRole("heading", { level: 1 })).toHaveText(fr.report.title);
  await expect(page.getByText(fr.report.target.passage)).toBeVisible();
  await expect(page).toHaveTitle(`${fr.report.title} · ${fr.app.name}`);
  await expect(page.locator("meta[name=robots]")).toHaveAttribute("content", /noindex/);

  // Nothing leaves without the declaration of good faith.
  await page
    .getByRole("combobox", { name: fr.report.categoryLabel })
    .selectOption({ label: fr.report.categories.out_of_context });
  await page
    .getByRole("textbox", { name: fr.report.explanationLabel })
    .fill("La phrase répondait à une question que le passage ne montre pas (jeu de test).");
  await page.getByRole("button", { name: fr.report.submit }).click();
  await expect(
    page.getByRole("alert").filter({ hasText: fr.report.errors.goodFaith }),
  ).toBeVisible();

  await page.getByRole("textbox", { name: fr.report.emailLabel }).fill("lectrice@example.org");
  await page.getByRole("checkbox", { name: fr.report.goodFaith }).check();
  await page.getByRole("button", { name: fr.report.submit }).click();

  await expectReference(page);
  await expect(page.getByText(fr.report.sent)).toBeVisible();
  // The mailer of the test API takes the message and sends nothing.
  await expect(page.getByText(fr.report.acknowledged)).toBeVisible();
  await expect(page.getByRole("button", { name: fr.report.submit })).toHaveCount(0);
});

// The page of a form stays in the browser, hidden, when the reader leaves it (Next keeps the
// last pages): what was typed or sent for a content must not be there for the next one.
test("the report form starts again for another passage of the same visit", async ({ page }) => {
  await search(page, "Personne A");
  const reportLinks = column(page, fr.columns.supports).locator('a[href^="/signaler?passage="]');
  const category = page.getByRole("combobox", { name: fr.report.categoryLabel });
  const explanation = page.getByRole("textbox", { name: fr.report.explanationLabel });
  const goodFaith = page.getByRole("checkbox", { name: fr.report.goodFaith });
  const submit = page.getByRole("button", { name: fr.report.submit });
  /** Follow "Signaler" on the passage at `index` of the column; its identifier. */
  async function open(index: number): Promise<string> {
    const href = (await reportLinks.nth(index).getAttribute("href"))!;
    await openMore(column(page, fr.columns.supports).getByRole("article").nth(index));
    await reportLinks.nth(index).click();
    await page.waitForURL((url) => `${url.pathname}${url.search}` === href);
    return new URLSearchParams(href.split("?")[1]).get("passage")!;
  }
  async function backToResults(): Promise<void> {
    await page.goBack();
    await page.waitForURL(/\/recherche\/[0-9a-f-]{36}$/);
  }

  // Typed for a first passage, never sent.
  const first = await open(0);
  await category.selectOption({ label: fr.report.categories.other });
  await explanation.fill("Écrit pour le premier passage et jamais envoyé (jeu de test).");
  await page.getByRole("textbox", { name: fr.report.emailLabel }).fill("lectrice@example.org");
  await goodFaith.check();
  await backToResults();

  // The form of a second passage is empty, and what it sends names that passage.
  const second = await open(1);
  expect(second).not.toBe(first);
  await expect(submit).toBeVisible();
  await expect(category).toHaveValue("");
  await expect(explanation).toHaveValue("");
  await expect(page.getByRole("textbox", { name: fr.report.emailLabel })).toHaveValue("");
  await expect(goodFaith).not.toBeChecked();
  await category.selectOption({ label: fr.report.categories.out_of_context });
  await explanation.fill("Écrit pour le deuxième passage, et envoyé (jeu de test).");
  await goodFaith.check();
  const sent = page.waitForRequest(
    (request) => request.method() === "POST" && request.url().endsWith("/v1/reports"),
  );
  await submit.click();
  expect((await sent).postDataJSON()).toMatchObject({ target_type: "passage", target_id: second });
  await expectReference(page);
  await backToResults();

  // The receipt of the second passage is not the answer to a third one.
  const third = await open(2);
  expect(third).not.toBe(second);
  await expect(submit).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: fr.intake.reference })).toHaveCount(0);
  await expect(explanation).toHaveValue("");
});

test("a notice of illegal content asks who reports it", async ({ page }) => {
  await openFirstStatement(page);
  await page
    .getByRole("navigation", { name: fr.statement.actionsLabel })
    .getByRole("link", { name: fr.statement.report })
    .click();
  await page.waitForURL(/\/signaler\?parole=[0-9a-f-]{36}$/);

  await expect(page.getByText(fr.report.target.statement)).toBeVisible();
  await page
    .getByRole("combobox", { name: fr.report.categoryLabel })
    .selectOption({ label: fr.report.categories.privacy });
  await page
    .getByRole("textbox", { name: fr.report.explanationLabel })
    .fill("Ce propos révèle une information de la vie privée (jeu de test).");
  await page.getByRole("checkbox", { name: fr.report.goodFaith }).check();
  await page.getByRole("button", { name: fr.report.submit }).click();
  await expect(
    page.getByRole("alert").filter({ hasText: fr.report.errors.identity }),
  ).toBeVisible();

  await page.getByRole("textbox", { name: fr.report.nameLabel }).fill("Lectrice Exemple");
  await page.getByRole("textbox", { name: fr.report.emailLabel }).fill("lectrice@example.org");
  await page.getByRole("button", { name: fr.report.submit }).click();

  await expectReference(page);
});

test("a published reply appears on the statement page", async ({ page }) => {
  await openFirstStatement(page);

  const replies = page.getByRole("region", { name: fr.statement.repliesTitle });
  await expect(replies.getByRole("listitem")).toHaveCount(1);
  await expect(replies.getByRole("listitem")).toContainText(PUBLISHED_REPLY);
  await expect(replies.getByRole("listitem")).toContainText(fr.statement.replyBy.person);
  await expect(replies).toContainText(fr.statement.repliesNote);
  // Apart from the quote: the words of the source are in the only quotation of the page.
  await expect(replies.locator("blockquote, q")).toHaveCount(0);
  await expect(page.locator("blockquote:visible")).toHaveCount(1);
  await expect(page.locator("blockquote:visible")).not.toContainText(PUBLISHED_REPLY);
});

test("the person asks for a right of reply and gets a reference; nothing is shown before it is read", async ({
  page,
}) => {
  await openFirstStatement(page);
  const statementUrl = page.url().split("#")[0]!;
  await page
    .getByRole("navigation", { name: fr.statement.actionsLabel })
    .getByRole("link", { name: fr.statement.reply })
    .click();
  await page.waitForURL(/\/droit-de-reponse\?parole=[0-9a-f-]{36}$/);

  await expect(page.getByRole("heading", { level: 1 })).toHaveText(fr.reply.title);
  await page.getByRole("textbox", { name: fr.reply.nameLabel }).fill("Personne A");
  await page.getByRole("radio", { name: fr.reply.capacities.person }).check();
  await page.getByRole("textbox", { name: fr.reply.emailLabel }).fill("personne.a@example.org");
  const text = "Une seconde réponse, que personne n’a encore lue (jeu de test).";
  await page.getByRole("textbox", { name: fr.reply.textLabel }).fill(text);
  await page.getByRole("button", { name: fr.reply.submit }).click();

  await expectReference(page);
  await expect(page.getByText(fr.reply.sent)).toBeVisible();

  // A request is not a publication: the page of the statement still shows one reply.
  await page.goto(statementUrl);
  const replies = page.getByRole("region", { name: fr.statement.repliesTitle });
  await expect(replies.getByRole("listitem")).toHaveCount(1);
  await expect(page.getByText(text)).toHaveCount(0);
});

test("the reply form starts again for another statement of the same visit", async ({ page }) => {
  await search(page, "Personne A");
  const statementLinks = page.getByRole("main").locator('a[href^="/parole/"]');
  const statements = [
    ...new Set(
      await statementLinks.evaluateAll((links) =>
        links.map((link) => link.getAttribute("href")!.split("#")[0]!),
      ),
    ),
  ];
  expect(statements.length).toBeGreaterThan(1);
  const text = page.getByRole("textbox", { name: fr.reply.textLabel });
  /** From the results to the reply form of the statement at `index`. */
  async function open(index: number): Promise<void> {
    const statement = statements[index]!;
    const link = page.locator(`a[href^="${statement}#"]`);
    const card = page.getByRole("main").getByRole("article").filter({ has: link }).first();
    await openMore(card);
    await card.locator(link).click();
    await page.waitForURL((url) => url.pathname === statement);
    await page
      .getByRole("navigation", { name: fr.statement.actionsLabel })
      .getByRole("link", { name: fr.statement.reply })
      .click();
    await page.waitForURL(
      (url) => `${url.pathname}${url.search}` === `/droit-de-reponse?parole=${statement.slice(8)}`,
    );
  }

  await open(0);
  await page.getByRole("textbox", { name: fr.reply.nameLabel }).fill("Personne A");
  await page.getByRole("radio", { name: fr.reply.capacities.person }).check();
  await text.fill("Écrit pour la première prise de parole et jamais envoyé (jeu de test).");
  await page.goBack();
  await page.goBack();
  await page.waitForURL(/\/recherche\/[0-9a-f-]{36}$/);

  await open(1);
  await expect(page.getByRole("button", { name: fr.reply.submit })).toBeVisible();
  await expect(text).toHaveValue("");
  await expect(page.getByRole("textbox", { name: fr.reply.nameLabel })).toHaveValue("");
  await expect(page.getByRole("radio", { name: fr.reply.capacities.person })).not.toBeChecked();
});

test("the footer leads to the legal pages, which say who publishes the site", async ({ page }) => {
  await page.goto("/");
  const footer = page.getByRole("contentinfo").getByRole("navigation", { name: fr.footer.label });

  for (const name of LEGAL_PAGES) {
    await footer.getByRole("link", { name: fr.legal.titles[name] }).click();
    await page.waitForURL(new RegExp(`/${name}$`));
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(fr.legal.titles[name]);
    // The page one came from stays in the document, hidden: only the visible one counts.
    await expect(page.getByRole("main").getByText(DRAFT)).toBeVisible();
    await expect(page.getByRole("main")).toContainText(PUBLISHER);
    await expect(page).toHaveTitle(`${fr.legal.titles[name]} · ${fr.app.name}`);
  }
  // What the configuration does not give is said, not left blank.
  await page.goto("/mentions-legales");
  await expect(page.getByRole("main")).toContainText(onPage(fr.legal.missing));
});

test("the forms and the legal pages have no accessibility violation", async ({ page }) => {
  const id = "00000000-0000-4000-8000-000000000001";

  await page.goto(`/signaler?passage=${id}`);
  await expect(page.getByRole("button", { name: fr.report.submit })).toBeVisible();
  // With an error shown: the state a reader is the most likely to meet.
  await page.getByRole("button", { name: fr.report.submit }).click();
  await expect(
    page.getByRole("alert").filter({ hasText: fr.report.errors.category }),
  ).toBeVisible();
  const report = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(report.violations.map((violation) => violation.id)).toEqual([]);

  await page.goto(`/droit-de-reponse?parole=${id}`);
  await expect(page.getByRole("button", { name: fr.reply.submit })).toBeVisible();
  await page.getByRole("button", { name: fr.reply.submit }).click();
  await expect(page.getByRole("alert").filter({ hasText: fr.reply.errors.name })).toBeVisible();
  const reply = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(reply.violations.map((violation) => violation.id)).toEqual([]);

  for (const name of LEGAL_PAGES) {
    await page.goto(`/${name}`);
    await expect(page.getByRole("main").getByText(DRAFT)).toBeVisible();
    const legal = await new AxeBuilder({ page }).withTags(WCAG).analyze();
    expect(
      legal.violations.map((violation) => violation.id),
      name,
    ).toEqual([]);
  }
});

test.describe("without JavaScript", () => {
  test.use({ javaScriptEnabled: false });

  // The two forms are made in the browser: without a script, their pages say so in a
  // <noscript>. The browser of the test stops the scripts but still hides that element, as a
  // browser that runs them does: the test reads what the element holds, not what is painted.
  test("the pages of the two forms say that the forms need it", async ({ page }) => {
    const id = "00000000-0000-4000-8000-000000000001";
    const notice = page.getByRole("main").locator("noscript");

    await page.goto(`/signaler?passage=${id}`);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(fr.report.title);
    await expect(page.getByRole("button", { name: fr.report.submit })).toHaveCount(0);
    expect(await notice.textContent()).toContain(fr.intake.noScript);

    await page.goto(`/droit-de-reponse?parole=${id}`);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(fr.reply.title);
    await expect(page.getByRole("button", { name: fr.reply.submit })).toHaveCount(0);
    expect(await notice.textContent()).toContain(fr.intake.noScript);
  });
});
