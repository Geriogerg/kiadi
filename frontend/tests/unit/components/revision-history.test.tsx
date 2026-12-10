import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { RevisionHistory } from "@/components/revision-history";
import { fr } from "@/i18n/fr";
import { revision } from "../support/fixtures";

afterEach(cleanup);

const CORRECTION = revision(2, {
  text_diff: [
    { op: "equal", text: "Je " },
    { op: "delete", text: "soutiens" },
    { op: "insert", text: "refuse" },
    { op: "equal", text: " ce projet." },
  ],
});

function versions(): HTMLElement[] {
  return screen.getAllByRole("listitem");
}

describe("RevisionHistory", () => {
  it("lists each version with its number, date, author and reason, newest first", () => {
    render(<RevisionHistory revisions={[CORRECTION, revision(1)]} />);

    const [second, first] = versions();
    expect(versions().length).toBe(2);
    for (const text of [
      fr.history.version(2),
      fr.history.changed,
      "2 décembre 2026",
      fr.history.author.bot("bot:exemple"),
      fr.history.reason,
      "coquille corrigée",
    ]) {
      expect(second?.textContent).toContain(text);
    }
    for (const text of [
      fr.history.version(1),
      fr.history.created,
      "1er décembre 2026",
      "import by bot:exemple (adaptateur 1)",
    ]) {
      expect(first?.textContent).toContain(text);
    }
    expect(second?.querySelector("time")?.getAttribute("datetime")).toBe("2026-12-02T09:30:00Z");
  });

  it("names a person who wrote a version by their handle", () => {
    render(
      <RevisionHistory
        revisions={[revision(2, { author: { handle: "alice", kind: "human" } }), revision(1)]}
      />,
    );

    expect(versions()[0]?.textContent).toContain(fr.history.author.human("alice"));
  });

  it("signs a moderation decision by the moderation, naming no one", () => {
    render(
      <RevisionHistory
        revisions={[revision(2, { author: { handle: null, kind: "moderation" } }), revision(1)]}
      />,
    );

    expect(versions()[0]?.textContent).toContain(fr.history.author.moderation);
  });

  it("shows the words added and removed by a correction, also to a screen reader", () => {
    render(<RevisionHistory revisions={[CORRECTION, revision(1)]} />);

    const [second, first] = versions();
    const diff = within(second!).getByRole("group", { name: fr.history.textChanged });
    expect(diff.querySelector("del")?.textContent).toBe(`${fr.history.deleted}${fr.colon}soutiens`);
    expect(diff.querySelector("ins")?.textContent).toBe(`${fr.history.inserted}${fr.colon}refuse`);
    expect(diff.textContent).toContain("Je ");
    expect(diff.textContent).toContain(" ce projet.");
    expect(first?.querySelector("ins, del")).toBeNull();
  });

  it("shows a changed date, verification level or language, old then new", () => {
    render(
      <RevisionHistory
        revisions={[
          revision(2, {
            changes: [
              { field: "spoken_date", old: "2026-11-26", new: "2026-11" },
              { field: "verification_level", old: "official", new: "human_verified" },
              { field: "language", old: "fr", new: "en" },
            ],
          }),
          revision(1, {
            created: false,
            changes: [{ field: "spoken_date", old: "2026-11", new: null }],
          }),
        ]}
      />,
    );

    const changed = versions()[0]?.textContent;
    const line = (name: string, before: string, after: string) =>
      `${name}${fr.colon}${before}${fr.history.arrow}${after}`;
    expect(changed).toContain(
      line(fr.history.fields.spoken_date, "26 novembre 2026", "novembre 2026"),
    );
    expect(changed).toContain(
      line(
        fr.history.fields.verification_level,
        fr.passage.verification.official,
        fr.passage.verification.human_verified,
      ),
    );
    expect(changed).toContain(line(fr.history.fields.language, "fr", "en"));
    expect(versions()[1]?.textContent).toContain(
      line(fr.history.fields.spoken_date, "novembre 2026", fr.passage.dateUnknown),
    );
  });

  it("says when a version changed nothing a reader sees", () => {
    render(<RevisionHistory revisions={[revision(2, { technical: true }), revision(1)]} />);

    const [second, first] = versions();
    expect(second?.textContent).toContain(fr.history.technical);
    expect(first?.textContent).not.toContain(fr.history.technical);
  });

  it("says when what changed is not public", () => {
    render(<RevisionHistory revisions={[revision(2, { withheld: true }), revision(1)]} />);

    const [second, first] = versions();
    expect(second?.textContent).toContain(fr.history.withheld);
    expect(second?.textContent).toContain("coquille corrigée");
    expect(first?.textContent).not.toContain(fr.history.withheld);
  });
});
