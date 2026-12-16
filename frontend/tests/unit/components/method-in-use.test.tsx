import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MethodInUse } from "@/components/method-in-use";
import { fr } from "@/i18n/fr";
import { json, METHODOLOGY, problem } from "../support/fixtures";
import { stubFetch } from "../support/fetch";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

/** The value shown next to a name, in the list of the method. */
function value(name: string): string | null | undefined {
  return screen.getByText(name).nextElementSibling?.textContent;
}

describe("MethodInUse", () => {
  it("shows the version, the models and the thresholds in use", async () => {
    const sent = stubFetch(() => json(METHODOLOGY));
    render(<MethodInUse />);

    expect(screen.getByRole("status").textContent).toBe(fr.methodology.live.loading);
    expect(await screen.findByText("0123456789ab")).toBeDefined();
    expect(
      screen.getByRole("heading", { level: 2, name: fr.methodology.live.title }),
    ).toBeDefined();
    const live = fr.methodology.live;
    expect(value(live.retrieval)).toBe("hybrid-rrf@2");
    expect(value(live.embedder)).toBe("exemple/embedder@abc123");
    expect(value(live.reranker)).toBe(live.none);
    expect(value(live.passages)).toBe("20");
    expect(value(live.minWords)).toBe(live.words(12));
    expect(value(live.stance)).toBe(live.system("exemple", "modele-1", "stance_v2"));
    expect(value(live.minConfidence)).toBe("60 %");
    expect(value(live.conclusion)).toBe("conclusion@1");
    expect(value(live.conclusionMinimum)).toBe("3");
    expect(value(live.summary)).toBe(live.system("exemple", "modele-1", "summary_v1"));
    expect(sent.map((request) => request.url)).toEqual(["http://api.test/v1/methodology"]);
  });

  it("says what a server without classifier or summary writer does not do", async () => {
    const method = { ...METHODOLOGY.method!, stance: null, min_confidence: null, summary: null };
    stubFetch(() => json({ ...METHODOLOGY, method }));
    render(<MethodInUse />);

    await screen.findByText("0123456789ab");
    const live = fr.methodology.live;
    expect([value(live.stance), value(live.minConfidence), value(live.summary)]).toEqual([
      live.none,
      live.none,
      live.none,
    ]);
  });

  // S32: the local NLI model follows no prompt: what versions its labels are its thresholds.
  it("names the thresholds of an NLI model, not a prompt", async () => {
    const stance = {
      engine: "nli",
      engine_version: "exemple/nli@abc123",
      prompt_version: "nli-3way@off0.5-margin0.2",
    };
    stubFetch(() => json({ ...METHODOLOGY, method: { ...METHODOLOGY.method!, stance } }));
    render(<MethodInUse />);

    await screen.findByText("0123456789ab");
    const live = fr.methodology.live;
    expect(value(live.stance)).toBe(live.nli("exemple/nli@abc123", "nli-3way@off0.5-margin0.2"));
    expect(value(live.stance)).not.toContain("consigne");
  });

  it("says when the server runs no search", async () => {
    stubFetch(() => json({ method_version: null, method: null }));
    render(<MethodInUse />);

    expect(await screen.findByText(fr.methodology.live.unavailable)).toBeDefined();
  });

  it("says when the method cannot be loaded", async () => {
    stubFetch(() => problem(500));
    render(<MethodInUse />);

    expect((await screen.findByRole("alert")).textContent).toBe(fr.methodology.live.error);
  });
});
