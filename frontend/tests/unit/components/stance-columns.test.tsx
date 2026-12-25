import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { StanceColumns } from "@/components/stance-columns";
import { fr } from "@/i18n/fr";
import { passage, passageId, QUERY_ID } from "../support/fixtures";

afterEach(cleanup);

function column(name: string): HTMLElement {
  return screen.getByRole("region", { name });
}

describe("StanceColumns", () => {
  it("renders both columns even empty, with the empty text", () => {
    render(<StanceColumns passages={[]} queryId={QUERY_ID} />);

    for (const name of [fr.columns.supports, fr.columns.contradicts]) {
      expect(within(column(name)).getByRole("heading", { level: 2 }).textContent).toBe(name);
      expect(within(column(name)).getByText(fr.columns.empty)).toBeDefined();
    }
  });

  it("gives both columns the same width: two tracks of one equal grid", () => {
    render(<StanceColumns passages={[passage(1, "supports")]} queryId={QUERY_ID} />);
    const [supports, contradicts] = [column(fr.columns.supports), column(fr.columns.contradicts)];

    expect(supports.parentElement).toBe(contradicts.parentElement);
    expect(supports.parentElement?.className).toContain("md:grid-cols-2");
    expect(supports.parentElement?.children).toHaveLength(2);
    expect(supports.className).toBe(contradicts.className);
    expect(supports.className).toContain("min-w-0"); // a long word cannot widen its column
  });

  it("keeps the order of the search in each column", () => {
    const passages = [
      passage(1, "supports"),
      passage(2, "contradicts"),
      passage(3, "supports"),
      passage(5, "contradicts"),
      passage(8, "supports"),
    ];
    render(<StanceColumns passages={passages} queryId={QUERY_ID} />);

    const ranks = (name: string) =>
      within(column(name))
        .getAllByRole("article")
        .map((card) => within(card).getByRole("heading", { level: 3 }).textContent);

    expect(ranks(fr.columns.supports)).toEqual([1, 3, 8].map(fr.passage.heading));
    expect(ranks(fr.columns.contradicts)).toEqual([2, 5].map(fr.passage.heading));
    expect(within(column(fr.columns.supports)).getByText(fr.columns.count(3))).toBeDefined();
  });

  it("shows nuanced passages below, hides those off topic, and says why one is unclassified", () => {
    const passages = [
      passage(1, "nuanced"),
      passage(2, "off_topic"),
      passage(3, null, { unclassified: "budget" }),
    ];
    render(<StanceColumns passages={passages} queryId={QUERY_ID} />);

    const nuanced = column(fr.columns.nuanced);
    const unclassified = column(fr.columns.unclassified);
    expect(
      column(fr.columns.contradicts).compareDocumentPosition(nuanced) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(within(nuanced).getAllByRole("article")).toHaveLength(1);
    expect(within(unclassified).getByText(fr.passage.unclassified.budget)).toBeDefined();
    expect(screen.getAllByRole("article")).toHaveLength(2); // the off-topic passage is not shown
    expect(screen.queryByText(passages[1]!.text)).toBeNull();
  });

  it("shows no nuanced nor unclassified section without such passages", () => {
    render(<StanceColumns passages={[passage(1, "supports")]} queryId={QUERY_ID} />);

    expect(screen.queryByRole("region", { name: fr.columns.nuanced })).toBeNull();
    expect(screen.queryByRole("region", { name: fr.columns.unclassified })).toBeNull();
  });

  // S36: on a phone, one side at a time (the other is hidden by the style sheet, on a narrow
  // screen only: tests/e2e/responsive.spec.ts); both are always in the page.
  describe("the switch of a phone", () => {
    const BOTH = [passage(1, "supports"), passage(2, "contradicts"), passage(3, "supports")];
    const shown = () =>
      [fr.columns.supports, fr.columns.contradicts].map(
        (name) => column(name).dataset["shown"] === "true",
      );
    const choice = (name: string, count: number) =>
      screen.getByRole("button", { name: fr.columns.side(name, count) });

    it("shows one side and says how many passages each holds", () => {
      render(<StanceColumns passages={BOTH} queryId={QUERY_ID} />);
      const [supports, contradicts] = [
        choice(fr.columns.supports, 2),
        choice(fr.columns.contradicts, 1),
      ];

      expect(shown()).toEqual([true, false]);
      expect(supports.getAttribute("aria-pressed")).toBe("true");
      expect(contradicts.getAttribute("aria-pressed")).toBe("false");

      fireEvent.click(contradicts);

      expect(shown()).toEqual([false, true]);
      expect(supports.getAttribute("aria-pressed")).toBe("false");
      expect(contradicts.getAttribute("aria-pressed")).toBe("true");
    });

    it("shows the side of the passage a link of the page leads to, and goes to it", () => {
      render(<StanceColumns passages={BOTH} queryId={QUERY_ID} />);
      window.history.replaceState(null, "", `#passage-${passageId(2)}`);

      act(() => void window.dispatchEvent(new HashChangeEvent("hashchange")));

      expect(shown()).toEqual([false, true]);
      expect(document.activeElement?.id).toBe(`passage-${passageId(2)}`);
      window.history.replaceState(null, "", "/");
    });
  });
});
