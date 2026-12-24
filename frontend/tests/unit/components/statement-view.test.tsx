import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { StatementView } from "@/components/statement-view";
import { fr } from "@/i18n/fr";
import type { Statement } from "@/lib/paroles";
import {
  onPage,
  passageId,
  PERSON_ID,
  statement,
  STATEMENT_ID,
  TWEET_URL,
} from "../support/fixtures";

afterEach(cleanup);

const WAYBACK = "https://web.archive.org/web/2026/https://exemple.example/seance/1";

function view(changes: Partial<Statement> = {}, target: string | null = null) {
  return render(<StatementView statement={{ ...statement(), ...changes }} target={target} />);
}

function section(title: string): HTMLElement {
  return screen.getByRole("region", { name: title });
}

describe("StatementView", () => {
  it("shows who spoke, when, and every word in its language", () => {
    const { container } = view();

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(
      fr.statement.heading("Personne A"),
    );
    expect(container.querySelector("time")?.getAttribute("datetime")).toBe("2026-11-26");
    expect(container.querySelector("time")?.textContent).toBe("26 novembre 2026");
    const quote = container.querySelector("blockquote");
    expect(quote?.getAttribute("lang")).toBe("fr");
    expect(quote?.getAttribute("cite")).toBe("https://exemple.example/seance/1");
    expect(quote?.textContent).toBe("Premier passage. Deuxième passage. Troisième passage.");
  });

  it("links the name of the person to their profile", () => {
    view();

    const heading = screen.getByRole("heading", { level: 1 });
    expect(within(heading).getByRole("link", { name: "Personne A" }).getAttribute("href")).toBe(
      `/personne/${PERSON_ID}`,
    );
  });

  it("gives each passage its anchor and marks the one a link points to", () => {
    const { container } = view({}, passageId(2));

    const passages = [1, 2, 3].map((n) => container.querySelector(`#passage-${passageId(n)}`));
    expect(passages.map((item) => item?.textContent)).toEqual([
      "Premier passage.",
      "Deuxième passage.",
      "Troisième passage.",
    ]);
    expect(passages.map((item) => item?.getAttribute("aria-current"))).toEqual([
      null,
      "true",
      null,
    ]);
  });

  it("shows a date only as far as the source states it, and the text of an uncut statement", () => {
    const { container } = view({ spoken_date: null, passages: [] });

    expect(container.querySelector("time")).toBeNull();
    expect(container.querySelector("header")?.textContent).toContain(fr.passage.dateUnknown);
    expect(container.querySelector("blockquote")?.textContent).toBe(statement().text);
  });

  it("describes the source and links to the original", () => {
    view({ source_record_id: "9000006" });

    const source = section(fr.statement.sourceTitle);
    const link = within(source).getByRole("link", { name: fr.statement.sourceLink });
    expect(link.getAttribute("href")).toBe("https://exemple.example/seance/1");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer external");
    for (const text of [
      fr.passage.sourceKinds.parliament_record,
      "Assemblée fictive",
      "Séance du 26 novembre 2026",
      "etalab-2.0",
      "9000006",
    ]) {
      expect(source.textContent).toContain(text);
    }
  });

  // S22 (CLAUDE.md principle 1): words heard in a recording are shown with their moment, and
  // the recording opens there; a text shows none, even with a span (a record's video).
  it("shows the moment of a video and opens its source there", () => {
    const video = "https://www.youtube.com/watch?v=VideoFictiv1";
    view({
      source: { ...statement().source, kind: "video", url: video },
      moment: { start_ms: 65_000, end_ms: 90_000 },
    });

    const source = section(fr.statement.sourceTitle);
    const moment = [...source.querySelectorAll("dt")].find(
      (name) => name.textContent === fr.recording.moment,
    );
    expect(moment?.nextElementSibling?.textContent).toContain("1:05 – 1:30");
    const open = within(source).getByRole("link", { name: fr.recording.openAt("1:05") });
    expect(open.getAttribute("href")).toBe(`${video}&t=65`);
    expect(
      within(source).getByRole("link", { name: fr.statement.sourceLink }).getAttribute("href"),
    ).toBe(video);

    cleanup();
    view({ start_ms: 930_500, end_ms: 975_250, moment: null });
    expect(section(fr.statement.sourceTitle).textContent).not.toContain(fr.recording.moment);
  });

  // ADR-0034 point 14: a published tweet, its day as X wrote it, and its address on x.com.
  it("describes a tweet as such, with X, its day and a link to the tweet", () => {
    const { container } = view({
      spoken_date: "2025-02-13",
      layer: "community",
      verification_level: "auto_verified",
      contributor: "contributeur_fictif",
      contributor_kind: "human",
      source: {
        ...statement().source,
        kind: "social_post",
        url: TWEET_URL,
        title: null,
        published_date: null,
        publisher: "X",
        license: null,
      },
    });

    const day = container.querySelector("header time");
    expect(day?.getAttribute("datetime")).toBe("2025-02-13");
    expect(day?.textContent).toBe("13 février 2025");
    const source = section(fr.statement.sourceTitle);
    const facts = [...source.querySelectorAll("dt")].map((name) => [
      name.textContent,
      name.nextElementSibling?.textContent,
    ]);
    expect(facts).toEqual([
      [fr.statement.source.kind, fr.passage.tweet],
      [fr.statement.source.publisher, "X"],
    ]);
    const tweet = within(source).getByRole("link", { name: fr.statement.tweetLink });
    expect(tweet.getAttribute("href")).toBe(TWEET_URL);
    expect(tweet.getAttribute("rel")).toBe("noopener noreferrer external");
  });

  it("links to each public archived copy, with its date", () => {
    view({
      archives: [
        { provider: "wayback", url: WAYBACK, captured_at: "2026-11-27T08:00:00Z", status: "ok" },
        { provider: "internal_snapshot", url: null, captured_at: null, status: "ok" },
        { provider: "wayback", url: null, captured_at: null, status: "pending" },
      ],
    });

    const links = within(section(fr.statement.archivesTitle)).getAllByRole("link");
    expect(links.map((link) => [link.textContent, link.getAttribute("href")])).toEqual([
      [fr.statement.archive("27 novembre 2026"), WAYBACK],
    ]);
    expect(links[0]?.getAttribute("rel")).toBe("noopener noreferrer external");
  });

  it("says so when no archived copy exists", () => {
    view();

    const archives = section(fr.statement.archivesTitle);
    expect(within(archives).queryAllByRole("link")).toEqual([]);
    expect(archives.textContent).toContain(fr.statement.noArchive);
  });

  it.each(Object.keys(fr.passage.verification) as Statement["verification_level"][])(
    "explains the verification level %s",
    (level) => {
      view({ verification_level: level });

      const verification = section(fr.statement.verificationTitle);
      expect(verification.textContent).toContain(fr.passage.verification[level]);
      expect(verification.textContent).toContain(onPage(fr.statement.verificationHelp[level]));
    },
  );

  // A contributor who hid their profile is still named; nothing leads to a page that is not.
  it("names, without a link, a person who hid their profile", () => {
    const { container } = view({
      layer: "community",
      contributor: "alice",
      contributor_kind: "human",
      contributor_profile: false,
    });

    expect(section(fr.statement.verificationTitle).textContent).toContain(
      fr.statement.contributor.human("alice"),
    );
    expect(container.querySelector("a[href^='/contributeur']")).toBeNull();
  });

  it("names the contributor as a bot or as a person", () => {
    view();
    const bot = section(fr.statement.verificationTitle).textContent;
    cleanup();
    view({
      layer: "community",
      contributor: "alice",
      contributor_kind: "human",
      contributor_profile: true,
    });
    const human = section(fr.statement.verificationTitle).textContent;

    expect(bot).toContain(fr.statement.layer.curated);
    expect(bot).toContain(fr.statement.contributor.bot("bot:exemple"));
    expect(human).toContain(fr.statement.layer.community);
    expect(human).toContain(fr.statement.contributor.human("alice"));
    // A person's handle leads to their public profile (S24); a robot has none.
    expect(screen.getByRole("link", { name: "@alice" }).getAttribute("href")).toBe(
      "/contributeur/alice",
    );
    cleanup();
    view();
    expect(document.querySelector("a[href^='/contributeur']")).toBeNull();
  });

  it("shows what was said just before and just after, with who said it", () => {
    view();

    const context = section(fr.statement.contextTitle);
    const before = within(context).getByRole("group", { name: fr.context.before });
    expect(
      within(before)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual([
      `${fr.context.speaker("Personne B")} Question posée avant.`,
      `${fr.context.speaker("Personne C")} Remarque juste avant.`,
    ]);
    expect(within(context).getByRole("group", { name: fr.context.after }).textContent).toContain(
      "Réponse donnée après.",
    );
  });

  it("says so when nothing was said around", () => {
    view({ context: { before: [], after: [] } });

    expect(section(fr.statement.contextTitle).textContent).toContain(fr.context.none);
  });

  it("links to the right of reply and to the report page, with the statement", () => {
    view();

    const actions = screen.getByRole("navigation", { name: fr.statement.actionsLabel });
    expect(
      within(actions)
        .getAllByRole("link")
        .map((link) => [link.textContent, link.getAttribute("href")]),
    ).toEqual([
      [fr.statement.reply, `/droit-de-reponse?parole=${STATEMENT_ID}`],
      [fr.statement.report, `/signaler?parole=${STATEMENT_ID}`],
    ]);
  });

  it("shows a published reply under its own heading, apart from the quote", () => {
    const { container } = view({
      replies: [
        {
          text: "Ce propos répondait à une question précise.\nIl ne portait pas sur les pensions.",
          published_at: "2026-12-08T10:00:00Z",
          capacity: "person",
        },
        {
          text: "Seconde réponse, transmise plus tard.",
          published_at: "2026-12-09T09:00:00Z",
          capacity: "representative",
        },
      ],
    });

    const replies = section(fr.statement.repliesTitle);
    expect(replies.textContent).toContain(fr.statement.repliesNote);
    const items = within(replies).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]?.textContent).toContain(
      `${fr.statement.replyBy.person}${fr.statement.replyPublished}8 décembre 2026`,
    );
    expect(items[0]?.textContent).toContain("Ce propos répondait à une question précise.");
    expect(items[0]?.textContent).toContain("Il ne portait pas sur les pensions.");
    const published = items.map((item) => item.querySelector("time"));
    expect(published.map((time) => [time?.getAttribute("datetime"), time?.textContent])).toEqual([
      ["2026-12-08T10:00:00Z", "8 décembre 2026"],
      ["2026-12-09T09:00:00Z", "9 décembre 2026"],
    ]);
    expect(items[1]?.textContent).toContain(fr.statement.replyBy.representative);
    // A reply is never presented as a quote: the only quotation holds the words of the source.
    expect(replies.querySelector("blockquote, q, cite")).toBeNull();
    const quotes = container.querySelectorAll("blockquote");
    expect(quotes).toHaveLength(1);
    expect(quotes[0]?.textContent).toBe("Premier passage. Deuxième passage. Troisième passage.");
    expect(section(fr.statement.textTitle).contains(replies)).toBe(false);
    expect(section(fr.statement.textTitle).textContent).not.toContain("question précise");
  });

  it("has no reply section when no reply is published", () => {
    view();

    expect(screen.queryByRole("region", { name: fr.statement.repliesTitle })).toBeNull();
  });
});
