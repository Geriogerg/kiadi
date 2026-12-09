import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ReportForm } from "@/components/report-form";
import { fr } from "@/i18n/fr";
import type { ReportCategory } from "@/lib/paroles";
import { json, passageId, STATEMENT_ID } from "../support/fixtures";
import { stubFetch } from "../support/fetch";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

const REFERENCE = "5f0c1e9a-3b6d-4c2e-9a41-7d8e2b1c0f35";
const EXPLANATION = "La phrase répondait à une question que le passage ne montre pas.";
const received = (acknowledged: boolean) => () => json({ reference: REFERENCE, acknowledged }, 201);

/** Open the page as a link "Signaler" does. */
function show(query: string): void {
  window.history.replaceState(null, "", `/signaler${query}`);
  render(<ReportForm />);
}

function fill(category: ReportCategory, explanation = EXPLANATION): void {
  fireEvent.change(screen.getByRole("combobox", { name: fr.report.categoryLabel }), {
    target: { value: category },
  });
  fireEvent.change(screen.getByRole("textbox", { name: fr.report.explanationLabel }), {
    target: { value: explanation },
  });
}

function identify(name: string, email: string): void {
  fireEvent.change(screen.getByRole("textbox", { name: fr.report.nameLabel }), {
    target: { value: name },
  });
  fireEvent.change(screen.getByRole("textbox", { name: fr.report.emailLabel }), {
    target: { value: email },
  });
}

function declareGoodFaith(): void {
  fireEvent.click(screen.getByRole("checkbox", { name: fr.report.goodFaith }));
}

function send(): void {
  fireEvent.click(screen.getByRole("button", { name: fr.report.submit }));
}

describe("ReportForm", () => {
  it("names the reported content from the address and sends the notice", async () => {
    const sent = stubFetch(received(false));
    show(`?passage=${passageId(4)}`);

    expect(screen.getByText(fr.report.target.passage)).toBeDefined();
    fill("out_of_context");
    declareGoodFaith();
    send();

    const receipt = await screen.findByRole("status");
    expect(receipt.textContent).toContain(fr.report.sent);
    expect(receipt.textContent).toContain(REFERENCE);
    expect(receipt.textContent).toContain(fr.report.keepReference);
    expect(sent).toEqual([
      {
        url: "http://api.test/v1/reports",
        method: "POST",
        body: {
          target_type: "passage",
          target_id: passageId(4),
          category: "out_of_context",
          explanation: EXPLANATION,
          reporter_name: null,
          reporter_email: null,
          good_faith: true,
        },
      },
    ]);
    // Sent once: the form is gone.
    expect(screen.queryByRole("button", { name: fr.report.submit })).toBeNull();
  });

  it("reports a whole statement, with who reports it, and tells the acknowledgment left", async () => {
    const sent = stubFetch(received(true));
    show(`?parole=${STATEMENT_ID}`);

    expect(screen.getByText(fr.report.target.statement)).toBeDefined();
    expect(screen.getByRole("link", { name: fr.report.targetLink }).getAttribute("href")).toBe(
      `/parole/${STATEMENT_ID}`,
    );
    fill("wrong_attribution");
    identify("Lectrice Exemple", "lectrice@example.org");
    declareGoodFaith();
    send();

    const receipt = await screen.findByRole("status");
    expect(receipt.textContent).toContain(REFERENCE);
    expect(receipt.textContent).toContain(fr.report.acknowledged);
    expect(sent.map((request) => request.body)).toEqual([
      {
        target_type: "statement",
        target_id: STATEMENT_ID,
        category: "wrong_attribution",
        explanation: EXPLANATION,
        reporter_name: "Lectrice Exemple",
        reporter_email: "lectrice@example.org",
        good_faith: true,
      },
    ]);
  });

  it("says so when the acknowledgment could not leave yet", async () => {
    stubFetch(received(false));
    show(`?parole=${STATEMENT_ID}`);

    fill("other");
    identify("", "lectrice@example.org");
    declareGoodFaith();
    send();

    const receipt = await screen.findByRole("status");
    expect(receipt.textContent).toContain(REFERENCE);
    expect(receipt.textContent).toContain(fr.report.acknowledgedLater);
  });
});
