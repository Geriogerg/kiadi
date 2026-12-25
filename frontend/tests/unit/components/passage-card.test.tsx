import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { PassageCard } from "@/components/passage-card";
import { fr } from "@/i18n/fr";
import { onPage, passage, passageId, QUERY_ID, TWEET_SOURCE, TWEET_URL } from "../support/fixtures";

afterEach(cleanup);

/** Press "Plus": the actions and the details of the card. */
function openMore(rank: number): HTMLElement {
  const more = screen.getByRole("button", { name: fr.passage.moreLabel(rank) });
  fireEvent.click(more);
  return document.getElementById(more.getAttribute("aria-controls")!)!;
}

describe("PassageCard", () => {
  // S36: the words come first; what a reader must know to trust them needs no click.
  it("puts the words first, then what tells how far to trust them, without a click", () => {
    const item = passage(3, "supports", {
      layer: "community",
      verification_level: "unverifiable",
      contributor: "zoe",
      contributor_profile: true,
      flags: ["reported_speech"],
    });
    const { container } = render(<PassageCard passage={item} queryId={QUERY_ID} />);

    const quote = container.querySelector("blockquote")!;
    for (const shown of [
      container.querySelector("time")!,
      screen.getByRole("link", { name: /Séance du 26 novembre 2026/ }),
      screen.getByText(fr.passage.verification.unverifiable),
      screen.getByRole("link", { name: fr.passage.community("zoe") }),
      screen.getByText(fr.passage.flags.reported_speech),
    ]) {
      expect(quote.compareDocumentPosition(shown) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      expect(shown.closest("[hidden]")).toBeNull();
    }
  });

  it("keeps its actions and its details behind one button, open or closed", () => {
    render(<PassageCard passage={passage(4, "contradicts")} queryId={QUERY_ID} />);
    const more = screen.getByRole("button", { name: fr.passage.moreLabel(4) });

    expect(more.textContent).toBe(fr.passage.more);
    expect(more.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("link", { name: fr.passage.reportLabel(4) })).toBeNull();
    expect(screen.queryByRole("button", { name: fr.context.showLabel(4) })).toBeNull();

    const panel = openMore(4);
    expect(within(panel).getByRole("link", { name: fr.passage.reportLabel(4) })).toBeDefined();
    const less = screen.getByRole("button", { name: fr.passage.lessLabel(4) });
    expect(less).toBe(more); // the focus stays on it
    expect(less.textContent).toBe(fr.passage.less);
    expect(less.getAttribute("aria-expanded")).toBe("true");

    fireEvent.click(less);
    expect(screen.queryByRole("link", { name: fr.passage.reportLabel(4) })).toBeNull();
  });

  it("keeps what was typed in it when it is closed and opened again", () => {
    render(<PassageCard passage={passage(4, "contradicts")} queryId={QUERY_ID} />);
    openMore(4);
    fireEvent.click(screen.getByRole("button", { name: fr.feedback.openLabel(4) }));
    fireEvent.change(screen.getByRole("textbox", { name: fr.feedback.commentLabel }), {
      target: { value: "Un autre sujet." },
    });

    fireEvent.click(screen.getByRole("button", { name: fr.passage.lessLabel(4) }));
    openMore(4);

    const comment = screen.getByRole("textbox", { name: fr.feedback.commentLabel });
    expect((comment as HTMLTextAreaElement).value).toBe("Un autre sujet.");
  });

  it("shows the excerpt, its evidence, date, publisher, verification, confidence and source", () => {
    const item = passage(3, "supports");
    const { container } = render(<PassageCard passage={item} queryId={QUERY_ID} />);

    const card = screen.getByRole("article", { name: fr.passage.heading(3) });
    expect(card.id).toBe(`passage-${passageId(3)}`);
    expect(card.getAttribute("tabindex")).toBe("-1"); // a summary reference can move focus here
    const quote = container.querySelector("blockquote");
    expect(quote?.textContent).toBe(item.text);
    expect(quote?.getAttribute("lang")).toBe("fr"); // the words stay in their own language
    expect(quote?.getAttribute("cite")).toBe(item.source.url);
    expect(container.querySelector("mark")?.textContent).toBe("je soutiens");
    const time = container.querySelector("time");
    expect(time?.textContent).toBe("26 novembre 2026");
    expect(time?.getAttribute("datetime")).toBe("2026-11-26");
    expect(within(card).getByText(fr.passage.verification.official)).toBeDefined();
    const source = within(card).getByRole("link", { name: /Séance du 26 novembre 2026/ });
    expect(source.getAttribute("href")).toBe("https://exemple.example/seance/1");
    expect(source.getAttribute("rel")).toContain("noopener");
    const details = openMore(3).textContent ?? "";
    expect(onPage(details)).toContain(onPage(fr.passage.confidence("90\u00a0%")));
    expect(details).toContain("Assemblée fictive");
    expect(details).toContain(fr.passage.sourceKinds.parliament_record);
    expect(details).toContain(fr.passage.sourceLicense("etalab-2.0"));
  });

  it("shows a date with the precision the source stated, or says it is unknown", () => {
    const { container, rerender } = render(
      <PassageCard passage={passage(1, "supports", { spoken: "2026-11" })} queryId={QUERY_ID} />,
    );
    expect(container.querySelector("time")?.textContent).toBe("novembre 2026");

    rerender(<PassageCard passage={passage(1, "supports", { spoken: null })} queryId={QUERY_ID} />);
    expect(container.querySelector("time")).toBeNull();
    expect(screen.getByText(fr.passage.dateUnknown)).toBeDefined();
  });

  it("names the source by its site when it has no title", () => {
    const item = passage(1, "supports");
    item.source = { ...item.source, title: null, publisher: null, license: null };
    render(<PassageCard passage={item} queryId={QUERY_ID} />);

    expect(screen.getByRole("link", { name: /exemple\.example/ })).toBeDefined();
  });

  // S22 (CLAUDE.md principle 1): a passage heard in a recording gives its moment beside its
  // source, and opens the recording there; a text's gives none.
  it("writes the moment of a video beside its source and opens it there", () => {
    const video = "https://www.youtube.com/watch?v=VideoFictiv1";
    const item = passage(1, "supports", {
      source: { kind: "video", url: video, title: null, publisher: null, license: null },
      moment: { start_ms: 65_000, end_ms: 90_000 },
    });
    render(<PassageCard passage={item} queryId={QUERY_ID} />);

    const card = screen.getByRole("article", { name: fr.passage.heading(1) });
    expect(onPage(card.textContent ?? "")).toContain(
      onPage(`${fr.recording.moment}${fr.colon}1:05 – 1:30`),
    );
    const open = within(card).getByRole("link", { name: fr.recording.openAt("1:05") });
    expect(open.getAttribute("href")).toBe(`${video}&t=65`);

    cleanup();
    render(<PassageCard passage={passage(1, "supports")} queryId={QUERY_ID} />);
    expect(screen.getByRole("article").textContent).not.toContain(fr.recording.moment);
  });

  // ADR-0034 point 14: a published tweet has its day, to the day, and its address on x.com.
  it("names a tweet and X, gives its day and links to the tweet", () => {
    const item = passage(1, "supports", {
      spoken: "2025-02-13",
      layer: "community",
      verification_level: "auto_verified",
      contributor: "contributeur_fictif",
      source: TWEET_SOURCE,
    });
    const { container } = render(<PassageCard passage={item} queryId={QUERY_ID} />);

    const card = screen.getByRole("article", { name: fr.passage.heading(1) });
    const tweet = within(card).getByRole("link", { name: fr.passage.tweet });
    expect(tweet.getAttribute("href")).toBe(TWEET_URL);
    expect(tweet.getAttribute("rel")).toBe("noopener noreferrer external");
    expect(openMore(1).textContent).toContain("X");
    const time = container.querySelector("time");
    expect(time?.getAttribute("datetime")).toBe("2025-02-13");
    expect(time?.textContent).toBe("13 février 2025");
    expect(within(card).getByText(fr.passage.verification.auto_verified)).toBeDefined();
  });

  it("a community passage shows its verification label and its contributor", () => {
    const item = passage(1, "supports", {
      layer: "community",
      verification_level: "quote_found_unrated_source",
      contributor: "zoe",
      contributor_profile: true,
    });
    render(<PassageCard passage={item} queryId={QUERY_ID} />);

    expect(screen.getByText(fr.passage.community("zoe"))).toBeDefined();
    expect(screen.getByText(fr.passage.verification.quote_found_unrated_source)).toBeDefined();
    // Their public profile (S24).
    expect(
      screen.getByRole("link", { name: fr.passage.community("zoe") }).getAttribute("href"),
    ).toBe("/contributeur/zoe");
  });

  it("a community passage names, without a link, a contributor who hid their profile", () => {
    const item = passage(1, "supports", {
      layer: "community",
      verification_level: "quote_found_unrated_source",
      contributor: "zoe",
      contributor_profile: false,
    });
    const { container } = render(<PassageCard passage={item} queryId={QUERY_ID} />);

    expect(screen.getByText(fr.passage.community("zoe"))).toBeDefined();
    expect(container.querySelector("a[href^='/contributeur']")).toBeNull();
  });

  it("a curated passage does not name its import bot", () => {
    const { container } = render(
      <PassageCard passage={passage(1, "supports")} queryId={QUERY_ID} />,
    );

    expect(screen.queryByText(/bot:exemple/)).toBeNull();
    expect(container.querySelector("a[href^='/contributeur']")).toBeNull();
  });

  it("shows the flags of the label", () => {
    const item = passage(1, "supports", { flags: ["reported_speech", "irony_suspected"] });
    render(<PassageCard passage={item} queryId={QUERY_ID} />);

    expect(screen.getByText(fr.passage.flags.reported_speech)).toBeDefined();
    expect(screen.getByText(fr.passage.flags.irony_suspected)).toBeDefined();
  });

  it("offers the context, feedback on the label and a report", () => {
    render(<PassageCard passage={passage(4, "contradicts")} queryId={QUERY_ID} />);
    openMore(4);

    expect(screen.getByRole("button", { name: fr.context.showLabel(4) })).toBeDefined();
    expect(screen.getByRole("button", { name: fr.feedback.openLabel(4) })).toBeDefined();
    expect(screen.getByRole("link", { name: fr.passage.reportLabel(4) }).getAttribute("href")).toBe(
      `/signaler?passage=${passageId(4)}`,
    );
  });

  it("an unclassified passage says why and offers no feedback on a label it does not have", () => {
    const item = passage(2, null, { unclassified: "unavailable" });
    const { container } = render(<PassageCard passage={item} queryId={QUERY_ID} />);

    expect(screen.getByText(fr.passage.unclassified.unavailable)).toBeDefined();
    openMore(2);
    expect(screen.queryByRole("button", { name: fr.feedback.openLabel(2) })).toBeNull();
    expect(container.querySelector("mark")).toBeNull();
    expect(screen.getByRole("link", { name: fr.passage.reportLabel(2) })).toBeDefined();
  });

  it("links to the page of the statement, at the passage", () => {
    const item = passage(3, "supports");
    render(<PassageCard passage={item} queryId={QUERY_ID} />);
    openMore(3);

    const link = screen.getByRole("link", { name: fr.passage.statementLinkLabel(3) });
    expect(link.textContent).toBe(fr.passage.statementLink);
    expect(link.getAttribute("href")).toBe(
      `/parole/${item.statement_id}#passage-${item.passage_id}`,
    );
  });
});
