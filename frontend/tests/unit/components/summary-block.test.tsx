import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { SummaryBlock } from "@/components/summary-block";
import { fr } from "@/i18n/fr";
import { passage, passageId } from "../support/fixtures";

afterEach(cleanup);

const PASSAGES = [
  passage(1, "supports"),
  passage(2, "off_topic"),
  passage(4, "contradicts"),
  passage(7, "nuanced"),
];

function summary(...sentences: [string, number[]][]) {
  return {
    sentences: sentences.map(([text, ranks]) => ({ text, passage_ids: ranks.map(passageId) })),
    reason: null,
    cached: false,
  };
}

describe("SummaryBlock", () => {
  it("each sentence links to the passages it cites", () => {
    const written = summary(
      ["Un passage soutient la réforme.", [1]],
      ["Deux passages s’y opposent ou la nuancent.", [4, 7]],
    );
    render(<SummaryBlock summary={written} passages={PASSAGES} />);

    expect(screen.getByRole("heading", { level: 2, name: fr.summary.title })).toBeDefined();
    expect(screen.getByText(fr.summary.generated)).toBeDefined();
    const [first, second] = screen.getAllByRole("listitem");
    expect(first?.textContent).toContain("Un passage soutient la réforme.");
    const links = (item: HTMLElement | undefined) =>
      within(item!)
        .getAllByRole("link")
        .map((link) => [link.getAttribute("aria-label"), link.getAttribute("href")]);
    expect(links(first)).toEqual([[fr.summary.reference(1), `#passage-${passageId(1)}`]]);
    expect(links(second)).toEqual([
      [fr.summary.reference(4), `#passage-${passageId(4)}`],
      [fr.summary.reference(7), `#passage-${passageId(7)}`],
    ]);
  });

  it("a reference moves focus to the passage it cites", () => {
    render(
      <>
        <SummaryBlock summary={summary(["Une phrase.", [4]])} passages={PASSAGES} />
        <article id={`passage-${passageId(4)}`} tabIndex={-1} />
      </>,
    );

    screen.getByRole("link", { name: fr.summary.reference(4) }).click();

    expect(document.activeElement?.id).toBe(`passage-${passageId(4)}`);
  });

  // Everything shown rests on a passage shown: checked by the API, and again here.
  it("a sentence citing a passage that is not shown is not rendered", () => {
    const written = summary(
      ["Phrase fondée.", [1]],
      ["Phrase sur un passage hors sujet.", [2]],
      ["Phrase sur un passage inconnu.", [1, 99]],
      ["Phrase sans renvoi.", []],
    );
    render(<SummaryBlock summary={written} passages={PASSAGES} />);

    expect(screen.getAllByRole("listitem").map((item) => item.textContent)).toEqual([
      expect.stringContaining("Phrase fondée."),
    ]);
    expect(screen.queryByText(/hors sujet|inconnu|sans renvoi/)).toBeNull();
  });

  it("says there is no summary when no sentence can be shown", () => {
    render(<SummaryBlock summary={summary(["Phrase infondée.", [99]])} passages={PASSAGES} />);

    expect(screen.getByText(fr.summary.none)).toBeDefined();
    expect(screen.queryByText(fr.summary.generated)).toBeNull();
  });

  it.each(["no_passages", "budget", "invalid", "error", "outdated", "unavailable"] as const)(
    "no summary says why: %s",
    (reason) => {
      render(
        <SummaryBlock summary={{ sentences: [], reason, cached: false }} passages={PASSAGES} />,
      );

      expect(screen.getByText(fr.summary.reasons[reason])).toBeDefined();
    },
  );

  it("waits for the summary while the search is running", () => {
    render(<SummaryBlock summary={null} passages={PASSAGES} />);

    expect(screen.getByText(fr.summary.pending)).toBeDefined();
  });
});
