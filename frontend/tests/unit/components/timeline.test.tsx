import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { Timeline } from "@/components/timeline";
import { fr } from "@/i18n/fr";
import { NO_FILTERS } from "@/lib/profile";
import { onPage, PERSON_ID, timelineItem, TWEET_URL } from "../support/fixtures";

afterEach(cleanup);

const ITEMS = [
  timelineItem(1),
  timelineItem(2, { spoken_date: "2026-01" }),
  timelineItem(3, {
    spoken_date: "2025",
    excerpt: { text: "La suite du propos", cut_before: true, cut_after: true },
    source: {
      kind: "speech_text",
      url: "https://www.discours.example/2025/ecoles",
      title: null,
      publisher: null,
    },
    topics: [],
  }),
  timelineItem(4, { spoken_date: null }),
];

function show(items = ITEMS, next: string | null = null, filters = NO_FILTERS) {
  return render(
    <Timeline personId={PERSON_ID} items={items} nextCursor={next} filters={filters} />,
  );
}

describe("Timeline", () => {
  it("groups the statements by year, those without a date last", () => {
    show();

    const region = screen.getByRole("region", { name: fr.profile.timeline.title });
    expect(
      within(region)
        .getAllByRole("heading", { level: 3 })
        .map((heading) => heading.textContent),
    ).toEqual(["2026", "2025", fr.profile.timeline.undated]);
    expect(within(region).getAllByRole("article")).toHaveLength(4);
  });

  it("shows each date with the parts the source stated, and no other", () => {
    const { container } = show();

    const times = [...container.querySelectorAll("time")];
    expect(times.map((time) => [time.getAttribute("datetime"), time.textContent])).toEqual([
      ["2026-03-10", "10 mars 2026"],
      ["2026-01", "janvier 2026"],
      ["2025", "2025"],
    ]);
    expect(
      within(screen.getAllByRole("article")[3]!).getByText(fr.passage.dateUnknown),
    ).toBeDefined();
  });

  it("quotes the excerpt as it is and says when words lie around it", () => {
    const { container } = show();

    const quotes = [...container.querySelectorAll("blockquote")];
    // The words of the person, and nothing else, inside the quotation.
    expect(quotes.map((quote) => quote.querySelector("q, p")?.textContent)).toEqual([
      "Propos 1 : les petites pensions doivent suivre les prix.",
      "Propos 2 : les petites pensions doivent suivre les prix.",
      "La suite du propos",
      "Propos 4 : les petites pensions doivent suivre les prix.",
    ]);
    expect(quotes[0]!.textContent).not.toContain(fr.profile.timeline.cut);
    expect(quotes[2]!.textContent).toBe(
      onPage(`${fr.profile.timeline.cut} La suite du propos ${fr.profile.timeline.cut}`),
    );
    expect(quotes[0]!.getAttribute("cite")).toBe("https://exemple.example/seance/1");
    expect(quotes[0]!.getAttribute("lang")).toBeNull();
  });

  it("gives the source, the verification and the themes of each statement", () => {
    show();

    const [first, , third] = screen.getAllByRole("article");
    expect(within(first!).getByText(/Séance du 10 mars 2026/).textContent).toContain(
      "Assemblée fictive",
    );
    expect(within(first!).getByText(fr.passage.verification.official)).toBeDefined();
    expect(within(first!).getByText("Retraites")).toBeDefined();
    // Without a title, the kind of source and its site.
    expect(within(third!).getByText(/discours\.example/).textContent).toContain(
      fr.passage.sourceKinds.speech_text,
    );
  });

  // ADR-0034 point 14: a published tweet, named as one beside X, links to the tweet.
  // S22 (CLAUDE.md principle 1): words heard in a recording give their moment, and open there.
  it("writes the moment of a video beside its source and opens it there", () => {
    const video = "https://www.youtube.com/watch?v=VideoFictiv1";
    show([
      timelineItem(1, {
        source: { kind: "video", url: video, title: null, publisher: null },
        moment: { start_ms: 65_000, end_ms: 90_000 },
      }),
      timelineItem(2),
    ]);

    const [heard, written] = screen.getAllByRole("article");
    expect(onPage(heard?.textContent ?? "")).toContain(
      onPage(`${fr.recording.moment}${fr.colon}1:05 – 1:30`),
    );
    const open = within(heard!).getByRole("link", { name: fr.recording.openAt("1:05") });
    expect(open.getAttribute("href")).toBe(`${video}&t=65`);
    expect(written?.textContent).not.toContain(fr.recording.moment);
  });

  it("names a tweet and X, and links to the tweet", () => {
    show([
      timelineItem(1, {
        spoken_date: "2025-02-13",
        layer: "community",
        verification_level: "auto_verified",
        contributor: "contributeur_fictif",
        source: { kind: "social_post", url: TWEET_URL, title: null, publisher: "X" },
      }),
    ]);

    const tweet = within(screen.getByRole("article")).getByRole("link", {
      name: `${fr.passage.tweet}${fr.separator}X`,
    });
    expect(tweet.getAttribute("href")).toBe(TWEET_URL);
    expect(tweet.getAttribute("rel")).toBe("noopener noreferrer external");
    expect(screen.getByRole("article").querySelector("time")?.textContent).toBe("13 février 2025");
  });

  it("links each excerpt to its whole statement", () => {
    show();

    const links = screen.getAllByRole("link", { name: fr.profile.timeline.read });
    expect(links.map((item) => item.getAttribute("href"))).toEqual(
      ITEMS.map((item) => `/parole/${item.statement_id}`),
    );
  });

  it("names who brought a statement of the community", () => {
    show([
      timelineItem(1, { layer: "community", contributor: "camille", contributor_profile: true }),
    ]);

    expect(
      screen.getByRole("link", { name: fr.passage.community("camille") }).getAttribute("href"),
    ).toBe("/contributeur/camille");
  });

  // A contributor who hid their profile is still named; nothing leads to a page that is not.
  it("names, without a link, who brought it and hid their profile", () => {
    const { container } = show([
      timelineItem(1, { layer: "community", contributor: "camille", contributor_profile: false }),
    ]);

    expect(screen.getByText(fr.passage.community("camille"))).toBeDefined();
    expect(container.querySelector("a[href^='/contributeur']")).toBeNull();
  });

  it("links to no profile for a statement of an import", () => {
    const { container } = show([timelineItem(1)]);

    expect(container.querySelector("a[href^='/contributeur']")).toBeNull();
  });

  it("offers the next page with the same filters, and only when there is one", () => {
    const filters = { ...NO_FILTERS, theme: "retraites", to: "2026-03-10", cursor: "old" };
    const { rerender } = show(ITEMS, "next_1", filters);

    const next = screen.getByRole("link", { name: fr.profile.timeline.next });
    expect(next.getAttribute("href")).toBe(
      `/personne/${PERSON_ID}?theme=retraites&au=2026-03-10&curseur=next_1`,
    );
    expect(next.getAttribute("rel")).toBe("next");
    // On a later page, a way back to the start.
    expect(screen.getByRole("link", { name: fr.profile.timeline.first }).getAttribute("href")).toBe(
      `/personne/${PERSON_ID}?theme=retraites&au=2026-03-10`,
    );

    rerender(
      <Timeline personId={PERSON_ID} items={ITEMS} nextCursor={null} filters={NO_FILTERS} />,
    );
    expect(screen.queryByRole("link", { name: fr.profile.timeline.next })).toBeNull();
    expect(screen.queryByRole("link", { name: fr.profile.timeline.first })).toBeNull();
  });

  it("says so when nothing matches, with or without filters", () => {
    const { rerender } = show([]);

    expect(screen.getByText(fr.profile.timeline.empty)).toBeDefined();

    rerender(
      <Timeline
        personId={PERSON_ID}
        items={[]}
        nextCursor={null}
        filters={{ ...NO_FILTERS, theme: "sante" }}
      />,
    );
    expect(screen.getByText(fr.profile.timeline.emptyFiltered)).toBeDefined();
  });
});
