import AxeBuilder from "@axe-core/playwright";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { fr } from "../../src/i18n/fr";
import type { components } from "../../src/lib/api/schema";
import { onPage, WCAG } from "./support";

// The profile of a person (roadmap S14). In the test API (backend/tests/e2e_server.py) the
// statements of the fictional sitting are dated over three years, a few have no date, and
// their passages carry the themes of the synthetic taxonomy (backend/tests/fixtures/topics).
// Which passage gets which theme is the work of the fake embedder: the expected figures are
// read from the API, and the page must show the same.
type Schemas = components["schemas"];
const API = "http://127.0.0.1:8010";
const PAGE_SIZE = 20;

async function api<T>(request: APIRequestContext, path: string): Promise<T> {
  const response = await request.get(`${API}${path}`);
  expect(response.status(), path).toBe(200);
  return (await response.json()) as T;
}

async function personId(request: APIRequestContext, name = "Personne A"): Promise<string> {
  const found = await api<Schemas["PersonListOut"]>(request, "/v1/persons?q=personne");
  const person = found.persons.find((item) => item.display_name === name);
  expect(person, name).toBeDefined();
  return person!.id;
}

async function themes(
  request: APIRequestContext,
  id: string,
): Promise<Schemas["PersonTopicOut"][]> {
  return (await api<Schemas["PersonTopicsOut"]>(request, `/v1/persons/${id}/topics`)).topics;
}

function timelineOf(
  request: APIRequestContext,
  id: string,
  query = "",
): Promise<Schemas["TimelineOut"]> {
  return api(request, `/v1/persons/${id}/timeline?limit=50${query}`);
}

const topicsRegion = (page: Page) => page.getByRole("region", { name: fr.profile.topics.title });
const timelineRegion = (page: Page) =>
  page.getByRole("region", { name: fr.profile.timeline.title });
const statements = (page: Page) => timelineRegion(page).getByRole("article");

/** The statements a page links to, in order. */
async function shown(page: Page): Promise<string[]> {
  const links = statements(page).getByRole("link", { name: fr.profile.timeline.read });
  const hrefs = await links.evaluateAll((items) => items.map((item) => item.getAttribute("href")));
  return hrefs.map((href) => String(href).replace("/parole/", ""));
}

function topicLink(page: Page, label: string) {
  return topicsRegion(page).getByRole("link", { name: label });
}

test("the profile shows who the person is, their themes and their timeline", async ({
  page,
  request,
}) => {
  const id = await personId(request);
  const topics = await themes(request, id);
  const person = await api<Schemas["PersonDetailOut"]>(request, `/v1/persons/${id}`);
  const first = await timelineOf(request, id);
  await page.goto(`/personne/${id}`);

  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Personne A");
  // The name of a public person may be in the title; the page is not indexed.
  await expect(page).toHaveTitle(`${fr.profile.title("Personne A")} · ${fr.app.name}`);
  await expect(page.locator("meta[name=robots]")).toHaveAttribute("content", /noindex/);
  expect(person.coverage.statements).toBeGreaterThan(PAGE_SIZE);
  await expect(page.getByText(/prises de parole indexées/)).toContainText(
    `${person.coverage.statements} prises de parole indexées`,
  );
  // Its accounts on X (invented handles): the checked one, then the one only Wikidata gives,
  // marked; each links to its page on x.com.
  expect(person.x_accounts.map((account) => account.checked)).toEqual([true, false]);
  const accounts = page.getByRole("list", { name: fr.profile.xAccounts.title });
  await expect(accounts.getByRole("listitem")).toHaveText(
    person.x_accounts.map(({ handle, checked }) => {
      const mark = checked ? "" : fr.profile.xAccounts.unchecked;
      return new RegExp(`^${onPage(`${fr.profile.xAccounts.handle(handle)}${mark}`).source}$`);
    }),
  );
  for (const { handle } of person.x_accounts) {
    await expect(
      accounts.getByRole("link", { name: fr.profile.xAccounts.handle(handle), exact: true }),
    ).toHaveAttribute("href", `https://x.com/${handle}`);
  }
  // Every theme with its count, the most present first.
  expect(topics.length).toBeGreaterThanOrEqual(3);
  const items = topicsRegion(page).getByRole("listitem");
  await expect(items).toHaveCount(topics.length);
  for (const [index, topic] of topics.entries()) {
    await expect(items.nth(index)).toHaveText(
      onPage(`${topic.label} ${fr.profile.topics.count(topic.passages)}`),
    );
  }
  // One page of statements, newest first, under their years.
  await expect(statements(page)).toHaveCount(PAGE_SIZE);
  expect(await shown(page)).toEqual(
    first.items.slice(0, PAGE_SIZE).map((item) => item.statement_id),
  );
  const years = timelineRegion(page).getByRole("heading", { level: 3 });
  await expect(years.first()).toHaveText(String(first.items[0]!.spoken_date).slice(0, 4));
  await expect(statements(page).first().locator("blockquote p")).toHaveText(
    first.items[0]!.excerpt.text,
  );

  // An excerpt leads to its whole statement, and the name there leads back to the profile.
  await statements(page).first().getByRole("link", { name: fr.profile.timeline.read }).click();
  await page.waitForURL(`**/parole/${first.items[0]!.statement_id}`);
  const heading = page.getByRole("heading", { level: 1 });
  await expect(heading).toHaveText(fr.statement.heading("Personne A"));
  await heading.getByRole("link", { name: "Personne A" }).click();
  await page.waitForURL(`**/personne/${id}`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Personne A");
});

test("a theme and a period narrow the timeline", async ({ page, request }) => {
  const id = await personId(request);
  const topic = (await themes(request, id))[0]!;
  const about = await timelineOf(request, id, `&topic=${topic.slug}`);
  const day = about.items[0]!.spoken_date!;
  const thatDay = about.items.filter((item) => item.spoken_date === day);
  expect(about.items.length).toBeGreaterThan(thatDay.length);
  await page.goto(`/personne/${id}`);

  await topicLink(page, topic.label).click();
  await page.waitForURL(`**/personne/${id}?theme=${topic.slug}`);
  await expect(topicLink(page, topic.label)).toHaveAttribute("aria-current", "true");
  await expect(topicsRegion(page)).toContainText(topic.definition!);
  expect(await shown(page)).toEqual(
    about.items.slice(0, PAGE_SIZE).map((item) => item.statement_id),
  );
  // Each statement left carries the theme.
  const count = await statements(page).count();
  await expect(
    statements(page).filter({ has: page.getByRole("listitem").filter({ hasText: topic.label }) }),
  ).toHaveCount(count);

  await page.getByLabel(fr.profile.filters.from, { exact: true }).fill(day);
  await page.getByLabel(fr.profile.filters.to, { exact: true }).fill(day);
  await page.getByRole("button", { name: fr.profile.filters.submit }).click();
  await page.waitForURL(`**/personne/${id}?theme=${topic.slug}&du=${day}&au=${day}`);
  expect(await shown(page)).toEqual(thatDay.map((item) => item.statement_id));

  await page.getByRole("link", { name: fr.profile.filters.reset }).click();
  await page.waitForURL(`**/personne/${id}`);
  await expect(statements(page)).toHaveCount(PAGE_SIZE);
});

test("the next page continues the timeline, down to the statements without a date", async ({
  page,
  request,
}) => {
  const id = await personId(request);
  const whole = (await timelineOf(request, id)).items.map((item) => item.statement_id);
  await page.goto(`/personne/${id}`);
  const first = await shown(page);

  await page.getByRole("link", { name: fr.profile.timeline.next }).click();
  await page.waitForURL(/\/personne\/[0-9a-f-]{36}\?curseur=[\w-]+$/);
  const second = await shown(page);

  expect([...first, ...second]).toEqual(whole.slice(0, 2 * PAGE_SIZE));
  await page.getByRole("link", { name: fr.profile.timeline.first }).click();
  await page.waitForURL(`**/personne/${id}`);
  expect(await shown(page)).toEqual(first);

  // The last page ends with the statements that have no date, and offers no other page.
  let pages = 1;
  while ((await page.getByRole("link", { name: fr.profile.timeline.next }).count()) > 0) {
    const before = page.url();
    await page.getByRole("link", { name: fr.profile.timeline.next }).click();
    await page.waitForURL((url) => url.href !== before);
    pages += 1;
    expect(pages).toBeLessThan(20);
  }
  expect(pages).toBeGreaterThan(2);
  await expect(timelineRegion(page).getByRole("heading", { level: 3 }).last()).toHaveText(
    fr.profile.timeline.undated,
  );
  await expect(statements(page).last()).toContainText(fr.passage.dateUnknown);
});

test("the profile opens a search about its person", async ({ page, request }) => {
  const id = await personId(request, "Personne B");
  await page.goto(`/personne/${id}`);

  await page.getByRole("link", { name: fr.profile.search }).click();

  await page.waitForURL(`**/recherche?personne=${id}`);
  await expect(page.getByRole("combobox", { name: fr.search.personLabel })).toHaveValue(
    "Personne B",
  );
});

test.describe("without JavaScript", () => {
  test.use({ javaScriptEnabled: false });

  test("the profile is whole, and its filters still work", async ({ page, request }) => {
    const id = await personId(request);
    const topic = (await themes(request, id))[0]!;
    const about = await timelineOf(request, id, `&topic=${topic.slug}`);
    const day = about.items[0]!.spoken_date!;
    await page.goto(`/personne/${id}`);

    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Personne A");
    await expect(page).toHaveTitle(`${fr.profile.title("Personne A")} · ${fr.app.name}`);
    await expect(statements(page)).toHaveCount(PAGE_SIZE);
    await topicLink(page, topic.label).click();
    await page.waitForURL(`**/personne/${id}?theme=${topic.slug}`);
    expect(await shown(page)).toEqual(
      about.items.slice(0, PAGE_SIZE).map((item) => item.statement_id),
    );
    // The form is sent by the browser itself.
    await page.getByLabel(fr.profile.filters.from, { exact: true }).fill(day);
    await page.getByRole("button", { name: fr.profile.filters.submit }).click();
    await page.waitForURL((url) => url.searchParams.get("du") === day);
    expect(url(page).get("theme")).toBe(topic.slug);
    expect(await shown(page)).toEqual(
      about.items.filter((item) => item.spoken_date! >= day).map((item) => item.statement_id),
    );
  });
});

function url(page: Page): URLSearchParams {
  return new URL(page.url()).searchParams;
}

test("the server sends the whole profile in less than a second", async ({ request, baseURL }) => {
  const id = await personId(request);
  const first = (await timelineOf(request, id)).items[0]!;
  await request.get(`${baseURL}/personne/${id}`); // a first request, so that connections are open

  const started = Date.now();
  const response = await request.get(`${baseURL}/personne/${id}`);
  const html = await response.text();
  const elapsed = Date.now() - started;

  expect(response.status()).toBe(200);
  // Everything is in the document the server sent: nothing waits for a script.
  expect(html).toContain("Personne A</h1>");
  expect(html).toContain(fr.profile.timeline.title);
  expect(html).toContain(`/parole/${first.statement_id}`);
  expect(elapsed).toBeLessThan(1000);
});

test("the profile has no accessibility violation, filtered or not", async ({ page, request }) => {
  const id = await personId(request);
  const topic = (await themes(request, id))[0]!;

  for (const address of [`/personne/${id}`, `/personne/${id}?theme=${topic.slug}&du=2025-01-01`]) {
    await page.goto(address);
    await expect(statements(page).first()).toBeVisible();
    const results = await new AxeBuilder({ page }).withTags(WCAG).analyze();
    expect(results.violations, address).toEqual([]);
  }
});

test("a person the site does not show has no profile", async ({ page }) => {
  for (const id of ["33333333-3333-4333-8333-333333333333", "pas-un-identifiant"]) {
    await page.goto(`/personne/${id}`);

    await expect(page.getByRole("heading", { level: 1 })).toHaveText(fr.profile.fallbackTitle);
    await expect(page.getByText(fr.profile.notFound)).toBeVisible();
    await expect(page).toHaveTitle(`${fr.profile.fallbackTitle} · ${fr.app.name}`);
    const results = await new AxeBuilder({ page }).withTags(WCAG).analyze();
    expect(results.violations, id).toEqual([]);
  }
});
