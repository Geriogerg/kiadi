import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { ConclusionBlock } from "@/components/conclusion-block";
import { fr } from "@/i18n/fr";
import { conclusion, onPage } from "../support/fixtures";

afterEach(cleanup);

function formulaHref(): string | null {
  return screen.getByRole("link", { name: fr.conclusion.formulaLink }).getAttribute("href");
}

function sides(): string[] {
  const list = screen.getByRole("list", { name: fr.conclusion.sides });
  return within(list)
    .getAllByRole("listitem")
    .map((item) => onPage(item.textContent ?? ""));
}

/** The two parts of the bar: where each starts and ends, out of 100. */
function bar(container: HTMLElement): [number, number][] {
  return [...container.querySelectorAll("svg rect")].map((part) => {
    const [x, width] = ["x", "width"].map((name) => Number(part.getAttribute(name)));
    return [x!, x! + width!];
  });
}

describe("ConclusionBlock", () => {
  // S36: the bar draws the percentage the API gives, "pour" on the left; nothing is counted here.
  it.each([
    ["for", conclusion(9, 3), 75],
    ["against", conclusion(1, 3), 25],
    ["a tie", conclusion(2, 2), 50],
  ])("draws the share of the API: %s", (_, found, limit) => {
    const { container } = render(<ConclusionBlock conclusion={found} />);

    const [left, right] = bar(container);
    expect(left![0]).toBe(0);
    expect(right![1]).toBeCloseTo(100);
    expect((left![1] + right![0]) / 2).toBeCloseTo(limit);
    expect(container.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
    expect(container.querySelector("[style]")).toBeNull(); // the policy refuses inline styles
  });

  it.each([
    [conclusion(3, 0), "fill-for"],
    [conclusion(0, 3), "fill-against"],
  ])("draws one part when every passage is on one side", (found, colour) => {
    const { container } = render(<ConclusionBlock conclusion={found} />);

    expect(bar(container)).toEqual([[0, 100]]);
    expect(container.querySelector("svg rect")?.getAttribute("class")).toBe(colour);
  });

  it.each([[null], [undefined]])("draws no bar without a conclusion (%s)", (found) => {
    const { container } = render(<ConclusionBlock conclusion={found} />);

    expect(container.querySelector("svg")).toBeNull();
  });

  it("shows the share, the counts per column and the link to the formula", () => {
    render(<ConclusionBlock conclusion={conclusion(9, 3, 3)} />);

    expect(screen.getByRole("heading", { level: 2, name: fr.conclusion.title })).toBeDefined();
    expect(screen.getByText(onPage("75\u00a0% pour"))).toBeDefined();
    expect(screen.getByText("9 passages sur 12")).toBeDefined();
    // The words say each side and its count: the colours of the bar only repeat it.
    expect(sides()).toEqual(["Pour : 9", "Contre : 3"]);
    expect(screen.getByText(fr.conclusion.nuanced(3))).toBeDefined();
    expect(screen.getByText(fr.conclusion.computed)).toBeDefined();
    expect(formulaHref()).toBe("/methodologie#conclusion");
  });

  it("names the side against when it is the majority", () => {
    render(<ConclusionBlock conclusion={conclusion(1, 3)} />);

    expect(screen.getByText(onPage("75\u00a0% contre"))).toBeDefined();
    expect(screen.getByText("3 passages sur 4")).toBeDefined();
  });

  it("a tie shows 50 % and no side", () => {
    render(<ConclusionBlock conclusion={conclusion(2, 2, 1)} />);

    expect(screen.getByText(onPage(fr.conclusion.tie("50\u00a0%")))).toBeDefined();
    expect(screen.queryByText(/% pour$/)).toBeNull();
    expect(sides()).toEqual(["Pour : 2", "Contre : 2"]);
    expect(screen.getByText(fr.conclusion.nuanced(1))).toBeDefined();
  });

  it("says when there are too few passages to conclude", () => {
    render(<ConclusionBlock conclusion={null} />);

    expect(screen.getByText(fr.conclusion.none)).toBeDefined();
    expect(formulaHref()).toBe("/methodologie#conclusion");
  });

  it("waits while the passages are being classified", () => {
    render(<ConclusionBlock conclusion={undefined} />);

    expect(screen.getByText(fr.conclusion.pending)).toBeDefined();
    expect(screen.queryByText(fr.conclusion.none)).toBeNull();
  });
});
