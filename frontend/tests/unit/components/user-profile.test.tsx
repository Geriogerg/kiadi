import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import ContributorPage, * as contributorPage from "@/app/contributeur/[handle]/page";
import { fr } from "@/i18n/fr";
import {
  CONTRIBUTOR,
  contributorProfile,
  json,
  PAGE_URL,
  PERSON_ID,
  problem,
  STATEMENT_ID,
} from "../support/fixtures";
import { stubFetch, type Sent } from "../support/fetch";

const { contributor: texts } = fr;
const API = `http://api.test/v1/users/${CONTRIBUTOR}`;

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function show(
  handle = CONTRIBUTOR,
  query: Record<string, string | string[] | undefined> = {},
): Promise<void> {
  const props = { params: Promise.resolve({ handle }), searchParams: Promise.resolve(query) };
  render(await ContributorPage(props));
}

describe("the profile of a contributor", () => {
  it("has a fixed title: a handle may be a name its owner regrets", () => {
    expect(contributorPage.metadata.title).toBe(texts.title);
    expect("generateMetadata" in contributorPage).toBe(false);
  });

  it("shows the handle, the month of sign-up, the counts and the published statements", async () => {
    const sent: Sent[] = stubFetch(() => json(contributorProfile({ moderated: 2 })));
    await show();

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(`@${CONTRIBUTOR}`);
    expect(screen.getByText(texts.since("décembre 2026"))).toBeTruthy();
    expect(screen.getByText(texts.published(1))).toBeTruthy();
    expect(screen.getByText(texts.moderated(2))).toBeTruthy();
    const statements = screen.getByRole("region", { name: texts.statements });
    const [item] = within(statements).getAllByRole("article");
    expect(within(item!).getByRole("link", { name: "Personne A" }).getAttribute("href")).toBe(
      `/personne/${PERSON_ID}`,
    );
    expect(item!.textContent).toContain(contributorProfile().statements[0]?.excerpt.text);
    expect(item!.textContent).toContain(fr.passage.verification.auto_verified);
    expect(within(item!).getByRole("link", { name: texts.open }).getAttribute("href")).toBe(
      `/parole/${STATEMENT_ID}`,
    );
    expect(
      within(item!)
        .getByRole("link", { name: /Entretien fictif/ })
        .getAttribute("href"),
    ).toBe(PAGE_URL);
    expect(sent.map((request) => request.url)).toEqual([API]);
  });

  // S22 (CLAUDE.md principle 1): words heard in a recording give their moment, and open there.
  it("writes the moment of a video a contributor brought, and opens it there", async () => {
    const video = "https://www.youtube.com/watch?v=VideoFictiv1";
    const [statement] = contributorProfile().statements;
    stubFetch(() =>
      json(
        contributorProfile({
          statements: [
            {
              ...statement!,
              source: { kind: "video", url: video, title: null, publisher: null },
              moment: { start_ms: 65_000, end_ms: 90_000 },
            },
          ],
        }),
      ),
    );
    await show();

    const item = screen.getByRole("article");
    expect(item.textContent).toContain("1:05 – 1:30");
    const open = within(item).getByRole("link", { name: fr.recording.openAt("1:05") });
    expect(open.getAttribute("href")).toBe(`${video}&t=65`);
  });

  it("leads to the next page by an opaque cursor", async () => {
    const sent = stubFetch(() => json(contributorProfile({ next_cursor: "c_2" })));
    await show(CONTRIBUTOR, { curseur: "c_1" });

    expect(screen.getByRole("link", { name: texts.next }).getAttribute("href")).toBe(
      `/contributeur/${CONTRIBUTOR}?curseur=c_2`,
    );
    expect(screen.getByRole("link", { name: texts.first }).getAttribute("href")).toBe(
      `/contributeur/${CONTRIBUTOR}`,
    );
    expect(sent.map((request) => request.url)).toEqual([`${API}?cursor=c_1`]);
  });

  it("starts again from the most recent when the cursor of the address is no longer valid", async () => {
    const sent = stubFetch((request) =>
      request.url.includes("cursor=") ? problem(422) : json(contributorProfile()),
    );
    await show(CONTRIBUTOR, { curseur: "c_old" });

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(`@${CONTRIBUTOR}`);
    expect(screen.getByText(texts.staleCursor)).toBeTruthy();
    expect(screen.getAllByRole("article")).toHaveLength(1);
    expect(sent.map((request) => request.url)).toEqual([`${API}?cursor=c_old`, API]);
  });

  it("shows a deleted account under its anonymous handle, without a date", async () => {
    stubFetch(() =>
      json(contributorProfile({ handle: "deleted-user-0a1b2c3d", since: null, deleted: true })),
    );
    await show("deleted-user-0a1b2c3d");

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("@deleted-user-0a1b2c3d");
    expect(screen.getByText(texts.deleted)).toBeTruthy();
    expect(screen.queryByText(/Contribue depuis/)).toBeNull();
    expect(screen.getAllByRole("article")).toHaveLength(1);
  });

  it("says when nothing is published yet", async () => {
    stubFetch(() => json(contributorProfile({ published: 0, statements: [] })));
    await show();

    expect(screen.getByText(texts.none)).toBeTruthy();
    expect(screen.queryByRole("article")).toBeNull();
  });

  it.each([
    [problem(404), texts.notFound],
    [problem(422), texts.notFound],
    [problem(503), texts.error],
  ])("says why a profile cannot be shown (%#)", async (answer, message) => {
    stubFetch(() => answer.clone());
    await show();

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(texts.title);
    expect(screen.getByRole("alert").textContent).toBe(message);
  });
});
