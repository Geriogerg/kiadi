import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { Activity } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ReportForm } from "@/components/report-form";
import { fr } from "@/i18n/fr";
import type { ReportCategory } from "@/lib/paroles";
import { json, passageId, problem, STATEMENT_ID } from "../support/fixtures";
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
  // The form is made in the browser, from the address: what the server sends holds none, and
  // a browser that runs no script would show nothing in its place.
  it("says that it needs JavaScript in what the server sends", () => {
    const page = document.createElement("div");
    page.innerHTML = renderToStaticMarkup(<ReportForm />);

    expect(page.querySelector("form")).toBeNull();
    expect(page.querySelector("noscript")?.textContent).toContain(fr.intake.noScript);
  });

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

  // Next keeps the page of the form, hidden, when the reader leaves it, and shows the same one
  // again for the next "Signaler" link (cacheComponents): the form must not keep what it held.
  it("starts again when the address names another content", async () => {
    const sent = stubFetch(received(false));
    const page = (mode: "visible" | "hidden") => (
      <Activity mode={mode}>
        <ReportForm />
      </Activity>
    );
    window.history.replaceState(null, "", `/signaler?passage=${passageId(4)}`);
    const { rerender } = render(page("visible"));
    /** Leave the page, then come back to it by a link to another content. */
    const follow = (query: string) => {
      rerender(page("hidden"));
      window.history.pushState(null, "", `/signaler${query}`);
      rerender(page("visible"));
    };
    const explanation = () =>
      screen.getByRole("textbox", { name: fr.report.explanationLabel }) as HTMLTextAreaElement;

    fill("out_of_context");
    declareGoodFaith();
    send();
    expect((await screen.findByRole("status")).textContent).toContain(REFERENCE);

    // The receipt of the first passage is not the answer to a second one.
    follow(`?passage=${passageId(5)}`);
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.getByRole("button", { name: fr.report.submit })).toBeDefined();
    fill("defamation", "Écrit pour le deuxième passage, et jamais envoyé.");
    identify("Lectrice Exemple", "lectrice@example.org");
    declareGoodFaith();

    // Nothing typed for the second content follows the reader to a third one.
    follow(`?parole=${STATEMENT_ID}`);
    expect(screen.getByText(fr.report.target.statement)).toBeDefined();
    const category = screen.getByRole("combobox", { name: fr.report.categoryLabel });
    expect((category as HTMLSelectElement).value).toBe("");
    expect(explanation().value).toBe("");
    for (const name of [fr.report.nameLabel, fr.report.emailLabel]) {
      expect((screen.getByRole("textbox", { name }) as HTMLInputElement).value).toBe("");
    }
    const declaration = screen.getByRole("checkbox", { name: fr.report.goodFaith });
    expect((declaration as HTMLInputElement).checked).toBe(false);

    fill("other");
    declareGoodFaith();
    send();
    await screen.findByRole("status");
    expect(sent.map((request) => request.body)).toMatchObject([
      { target_type: "passage", target_id: passageId(4) },
      { target_type: "statement", target_id: STATEMENT_ID },
    ]);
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

  // Decision 4 of S15: a notice of illegal content names who sends it (domain/moderation.py).
  const ILLEGAL: ReportCategory[] = [
    "defamation",
    "privacy",
    "private_person",
    "copyright",
    "fake_or_deepfake",
    "other_illegal",
  ];
  const OTHERS: ReportCategory[] = ["wrong_attribution", "out_of_context", "not_a_quote", "other"];

  it("asks for a name and an e-mail only for illegal content", async () => {
    const identity = () =>
      [fr.report.nameLabel, fr.report.emailLabel].map(
        (name) => screen.getByRole("textbox", { name }) as HTMLInputElement,
      );

    for (const category of ILLEGAL) {
      const sent = stubFetch(received(true));
      show(`?passage=${passageId(4)}`);
      fill(category);
      declareGoodFaith();

      expect(
        identity().map((field) => field.required),
        category,
      ).toEqual([true, true]);
      expect(screen.getByText(fr.report.identityHint.required), category).toBeDefined();
      identify("Lectrice Exemple", " ");
      send();
      expect(screen.getByRole("alert").textContent, category).toBe(fr.report.errors.identity);
      expect(identity()[1]!.getAttribute("aria-invalid"), category).toBe("true");
      expect(sent, category).toEqual([]);

      identify("Lectrice Exemple", "lectrice@example.org");
      send();
      expect((await screen.findByRole("status")).textContent, category).toContain(REFERENCE);
      cleanup();
    }
    for (const category of OTHERS) {
      const sent = stubFetch(received(false));
      show(`?passage=${passageId(4)}`);
      fill(category);
      declareGoodFaith();

      expect(
        identity().map((field) => field.required),
        category,
      ).toEqual([false, false]);
      expect(screen.getByText(fr.report.identityHint.optional), category).toBeDefined();
      send();
      expect((await screen.findByRole("status")).textContent, category).toContain(REFERENCE);
      expect(sent, category).toHaveLength(1);
      cleanup();
    }
    // Every category of the contract is one or the other, and is offered.
    show(`?passage=${passageId(4)}`);
    const offered = screen
      .getAllByRole("option")
      .map((option) => option.getAttribute("value"))
      .filter(Boolean);
    expect([...offered].sort()).toEqual([...ILLEGAL, ...OTHERS].sort());
  });

  it("refuses to send without the good-faith declaration", async () => {
    const sent = stubFetch(received(false));
    show(`?passage=${passageId(4)}`);

    fill("out_of_context");
    send();

    expect(screen.getByRole("alert").textContent).toBe(fr.report.errors.goodFaith);
    expect(sent).toEqual([]);
    const declaration = screen.getByRole("checkbox", { name: fr.report.goodFaith });
    expect(declaration.getAttribute("aria-invalid")).toBe("true");
    expect((declaration as HTMLInputElement).required).toBe(true);

    declareGoodFaith();
    send();

    expect((await screen.findByRole("status")).textContent).toContain(REFERENCE);
  });

  it.each([
    [422, {}, fr.report.errors.invalid],
    [404, {}, fr.report.errors.gone],
    [429, { retry_after_s: 1500 }, fr.report.errors.limited(25)],
    [429, {}, fr.report.errors.limited(1)],
    [503, {}, fr.report.errors.unavailable],
    [500, {}, fr.report.errors.other],
  ])(
    "tells a refusal, a missing content and a limit apart (%i %o)",
    async (status, extra, message) => {
      stubFetch(() => problem(status, extra));
      show(`?passage=${passageId(4)}`);

      fill("out_of_context");
      declareGoodFaith();
      send();

      expect((await screen.findByRole("alert")).textContent).toBe(message);
      // What was typed is kept, and the notice can be sent again.
      const explanation = screen.getByRole("textbox", { name: fr.report.explanationLabel });
      expect((explanation as HTMLTextAreaElement).value).toBe(EXPLANATION);
      expect(
        screen.getByRole("button", { name: fr.report.submit }).getAttribute("aria-disabled"),
      ).toBe("false");
    },
  );

  it("says so when the service cannot be reached", async () => {
    stubFetch(() => {
      throw new TypeError("Failed to fetch");
    });
    show(`?passage=${passageId(4)}`);

    fill("out_of_context");
    declareGoodFaith();
    send();

    expect((await screen.findByRole("alert")).textContent).toBe(fr.report.errors.other);
  });

  it.each(["", "?passage=pas-un-identifiant", "?autre=1"])(
    "without a content to report, says where to start (%s)",
    (query) => {
      const sent = stubFetch(received(false));
      show(query);

      expect(screen.getByText(fr.report.noTarget)).toBeDefined();
      expect(screen.getByRole("link", { name: fr.report.start }).getAttribute("href")).toBe(
        "/recherche",
      );
      expect(screen.queryByRole("button", { name: fr.report.submit })).toBeNull();
      expect(sent).toEqual([]);
    },
  );

  it("asks for a category and a long enough explanation before sending anything", () => {
    const sent = stubFetch(received(false));
    show(`?passage=${passageId(4)}`);
    const category = screen.getByRole("combobox", { name: fr.report.categoryLabel });
    const explanation = screen.getByRole("textbox", { name: fr.report.explanationLabel });

    declareGoodFaith();
    send();
    expect(screen.getByRole("alert").textContent).toBe(fr.report.errors.category);
    expect(category.getAttribute("aria-invalid")).toBe("true");

    fill("other", "  Trop court.  ");
    send();
    expect(screen.getByRole("alert").textContent).toBe(fr.report.errors.explanation(20, 5000));
    expect(explanation.getAttribute("aria-invalid")).toBe("true");
    expect(category.getAttribute("aria-invalid")).toBeNull();
    expect(explanation.getAttribute("maxlength")).toBe("5000");
    expect(screen.getByText(fr.report.explanationHint(20, 5000))).toBeDefined();
    expect(sent).toEqual([]);
  });

  // The form is replaced by its receipt: without this, the keyboard and a screen reader are
  // left on nothing, and the reference the reader must keep may never be read out.
  it("moves the keyboard to the receipt once the notice is sent", async () => {
    stubFetch(received(false));
    show(`?passage=${passageId(4)}`);

    fill("out_of_context");
    declareGoodFaith();
    send();

    const receipt = await screen.findByRole("status");
    expect(document.activeElement).toBe(receipt);
  });

  it("moves the keyboard to the field it refuses", () => {
    stubFetch(received(false));
    show(`?passage=${passageId(4)}`);

    send();
    expect(document.activeElement).toBe(
      screen.getByRole("combobox", { name: fr.report.categoryLabel }),
    );

    fill("defamation");
    send();
    expect(document.activeElement).toBe(screen.getByRole("textbox", { name: fr.report.nameLabel }));

    identify("Camille Exemple", "camille@example.org");
    send();
    expect(document.activeElement).toBe(
      screen.getByRole("checkbox", { name: fr.report.goodFaith }),
    );
  });

  it("says which fields are required, and nothing of who reports before a motif is chosen", () => {
    show(`?passage=${passageId(4)}`);

    expect(screen.getByText(fr.report.required)).toBeDefined();
    expect(screen.getByText(fr.report.identityHint.unknown)).toBeDefined();
    expect(screen.queryByText(fr.report.identityHint.optional)).toBeNull();
  });

  it("drops a refusal about who reports when the motif no longer asks for it", () => {
    stubFetch(received(false));
    show(`?passage=${passageId(4)}`);
    const name = screen.getByRole("textbox", { name: fr.report.nameLabel });

    fill("defamation");
    declareGoodFaith();
    send();
    expect(screen.getByRole("alert").textContent).toBe(fr.report.errors.identity);

    fill("other");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(name.getAttribute("aria-invalid")).toBeNull();
  });
});
