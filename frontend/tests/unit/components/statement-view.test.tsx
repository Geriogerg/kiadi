import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { StatementView } from "@/components/statement-view";
import { fr } from "@/i18n/fr";
import type { Statement } from "@/lib/paroles";
import { onPage, passageId, PERSON_ID, statement, STATEMENT_ID } from "../support/fixtures";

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

  it("names the contributor as a bot or as a person", () => {
    view();
    const bot = section(fr.statement.verificationTitle).textContent;
    cleanup();
    view({ layer: "community", contributor: "alice", contributor_kind: "human" });
    const human = section(fr.statement.verificationTitle).textContent;

    expect(bot).toContain(fr.statement.layer.curated);
    expect(bot).toContain(fr.statement.contributor.bot("bot:exemple"));
    expect(human).toContain(fr.statement.layer.community);
    expect(human).toContain(fr.statement.contributor.human("alice"));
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
});
