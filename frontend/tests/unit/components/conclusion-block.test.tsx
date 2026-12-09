import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { ConclusionBlock } from "@/components/conclusion-block";
import { fr } from "@/i18n/fr";
import { conclusion, onPage } from "../support/fixtures";

afterEach(cleanup);

function formulaHref(): string | null {
  return screen.getByRole("link", { name: fr.conclusion.formulaLink }).getAttribute("href");
}

describe("ConclusionBlock", () => {
  it("shows the share, the counts per column and the link to the formula", () => {
    render(<ConclusionBlock conclusion={conclusion(9, 3, 3)} />);

    expect(screen.getByRole("heading", { level: 2, name: fr.conclusion.title })).toBeDefined();
    expect(screen.getByText(onPage("75\u00a0% pour"))).toBeDefined();
    expect(screen.getByText("9 passages sur 12")).toBeDefined();
    expect(screen.getByText("Pour : 9 · Contre : 3 · Nuancé : 3")).toBeDefined();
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
    expect(screen.getByText("Pour : 2 · Contre : 2 · Nuancé : 1")).toBeDefined();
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
