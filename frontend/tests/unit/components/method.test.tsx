import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { MethodBanner } from "@/components/method-banner";
import { TransparencyStats } from "@/components/transparency-stats";
import { fr } from "@/i18n/fr";

afterEach(cleanup);

describe("MethodBanner", () => {
  it("says how to read the results and links to the methodology", () => {
    render(<MethodBanner />);

    expect(screen.getByRole("note", { name: fr.banner.label }).textContent).toContain(
      fr.banner.text,
    );
    expect(screen.getByRole("link", { name: fr.banner.link }).getAttribute("href")).toBe(
      "/methodologie",
    );
  });
});

describe("TransparencyStats", () => {
  it("shows what was examined and the method version", () => {
    const stats = {
      examined: 20,
      off_topic: 7,
      unclassified: { budget: 2, error: 1 },
      source_kinds: { parliament_record: 20 },
      missing: 1,
    };
    render(<TransparencyStats stats={stats} methodVersion="0123456789ab" />);

    expect(screen.getByRole("heading", { level: 2, name: fr.stats.title })).toBeDefined();
    for (const text of [
      fr.stats.examined(20),
      fr.stats.offTopic(7),
      fr.stats.unclassified.budget(2),
      fr.stats.unclassified.error(1),
      fr.stats.missing(1),
      "0123456789ab",
    ]) {
      expect(screen.getByText(text)).toBeDefined();
    }
    expect(screen.getByRole("link", { name: fr.stats.methodLink }).getAttribute("href")).toBe(
      "/methodologie",
    );
  });

  it("leaves out what did not happen", () => {
    const stats = { examined: 3, off_topic: 0, unclassified: {}, source_kinds: {}, missing: 0 };
    render(<TransparencyStats stats={stats} methodVersion="0123456789ab" />);

    expect(screen.getByText(fr.stats.examined(3))).toBeDefined();
    expect(screen.queryByText(/hors sujet|non classés|plus affiché/)).toBeNull();
  });

  it("shows the method version before the search is done", () => {
    render(<TransparencyStats stats={null} methodVersion="0123456789ab" />);

    expect(screen.getByText("0123456789ab")).toBeDefined();
  });
});
