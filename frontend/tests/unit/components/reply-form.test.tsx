import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { Activity } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ReplyForm } from "@/components/reply-form";
import { fr } from "@/i18n/fr";
import type { ReplyCapacity } from "@/lib/paroles";
import { json, problem, STATEMENT_ID } from "../support/fixtures";
import { stubFetch } from "../support/fetch";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

const REFERENCE = "9d2b7c1e-4a5f-4e3d-8b6c-1f0a2e3d4c5b";
const TEXT = "Ce propos répondait à une question précise, que le compte rendu ne reprend pas.";
const received = (acknowledged: boolean) => () => json({ reference: REFERENCE, acknowledged }, 201);

/** Open the page as the link "Droit de réponse" of a statement does. */
function show(query = `?parole=${STATEMENT_ID}`): void {
  window.history.replaceState(null, "", `/droit-de-reponse${query}`);
  render(<ReplyForm />);
}

function type(label: string, value: string): void {
  fireEvent.change(screen.getByRole("textbox", { name: label }), { target: { value } });
}

function fill(capacity: ReplyCapacity | null = "person"): void {
  type(fr.reply.nameLabel, "Personne A");
  type(fr.reply.emailLabel, "personne.a@example.org");
  type(fr.reply.textLabel, TEXT);
  if (capacity !== null) {
    fireEvent.click(screen.getByRole("radio", { name: fr.reply.capacities[capacity] }));
  }
}

function send(): void {
  fireEvent.click(screen.getByRole("button", { name: fr.reply.submit }));
}

describe("ReplyForm", () => {
  // The form is made in the browser, from the address: what the server sends holds none, and
  // a browser that runs no script would show nothing in its place.
  it("says that it needs JavaScript in what the server sends", () => {
    const page = document.createElement("div");
    page.innerHTML = renderToStaticMarkup(<ReplyForm />);

    expect(page.querySelector("form")).toBeNull();
    expect(page.querySelector("noscript")?.textContent).toContain(fr.intake.noScript);
  });

  it("sends the request for the statement of the address", async () => {
    const sent = stubFetch(received(true));
    show();

    expect(screen.getByRole("link", { name: fr.reply.targetLink }).getAttribute("href")).toBe(
      `/parole/${STATEMENT_ID}`,
    );
    expect(screen.getByRole("radiogroup", { name: fr.reply.capacityLegend })).toBeDefined();
    fill("representative");
    send();

    const receipt = await screen.findByRole("status");
    expect(receipt.textContent).toContain(fr.reply.sent);
    expect(receipt.textContent).toContain(REFERENCE);
    expect(receipt.textContent).toContain(fr.reply.acknowledged);
    expect(sent).toEqual([
      {
        url: "http://api.test/v1/replies",
        method: "POST",
        body: {
          statement_id: STATEMENT_ID,
          requester_name: "Personne A",
          requester_capacity: "representative",
          requester_email: "personne.a@example.org",
          text: TEXT,
        },
      },
    ]);
    // Sent once: the form is gone.
    expect(screen.queryByRole("button", { name: fr.reply.submit })).toBeNull();
  });

  // Next keeps the page of the form, hidden, when the reader leaves it, and shows the same one
  // again for the next "Droit de réponse" link (cacheComponents).
  it("starts again when the address names another statement", async () => {
    const other = STATEMENT_ID.replace(/3$/, "4");
    const sent = stubFetch(received(true));
    const page = (mode: "visible" | "hidden") => (
      <Activity mode={mode}>
        <ReplyForm />
      </Activity>
    );
    window.history.replaceState(null, "", `/droit-de-reponse?parole=${STATEMENT_ID}`);
    const { rerender } = render(page("visible"));
    /** Leave the page, then come back to it by the link of another statement. */
    const follow = (statementId: string) => {
      rerender(page("hidden"));
      window.history.pushState(null, "", `/droit-de-reponse?parole=${statementId}`);
      rerender(page("visible"));
    };
    const value = (label: string) =>
      (screen.getByRole("textbox", { name: label }) as HTMLInputElement).value;

    fill();
    send();
    expect((await screen.findByRole("status")).textContent).toContain(REFERENCE);

    // The receipt of the first statement is not the answer to a second one.
    follow(other);
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.getByRole("link", { name: fr.reply.targetLink }).getAttribute("href")).toBe(
      `/parole/${other}`,
    );
    fill("representative");

    // Nothing typed for a statement follows the reader to another one.
    follow(STATEMENT_ID);
    expect(
      [fr.reply.nameLabel, fr.reply.emailLabel, fr.reply.textLabel].map((label) => value(label)),
    ).toEqual(["", "", ""]);
    for (const radio of screen.getAllByRole("radio")) {
      expect((radio as HTMLInputElement).checked).toBe(false);
    }
    expect(sent.map((request) => request.body)).toMatchObject([{ statement_id: STATEMENT_ID }]);
  });

  it("says so when the acknowledgment could not leave yet", async () => {
    stubFetch(received(false));
    show();

    fill();
    send();

    expect((await screen.findByRole("status")).textContent).toContain(fr.reply.acknowledgedLater);
  });

  it("asks for a name, a capacity, an address and a text before sending anything", () => {
    const sent = stubFetch(received(true));
    show();
    const field = (label: string) => screen.getByRole("textbox", { name: label });

    send();
    expect(screen.getByRole("alert").textContent).toBe(fr.reply.errors.name);
    expect(field(fr.reply.nameLabel).getAttribute("aria-invalid")).toBe("true");

    type(fr.reply.nameLabel, "Personne A");
    send();
    expect(screen.getByRole("alert").textContent).toBe(fr.reply.errors.capacity);

    fireEvent.click(screen.getByRole("radio", { name: fr.reply.capacities.person }));
    send();
    expect(screen.getByRole("alert").textContent).toBe(fr.reply.errors.email);
    expect(field(fr.reply.emailLabel).getAttribute("aria-invalid")).toBe("true");

    type(fr.reply.emailLabel, "personne.a@example.org");
    type(fr.reply.textLabel, "   ");
    send();
    expect(screen.getByRole("alert").textContent).toBe(fr.reply.errors.text(5000));
    expect(field(fr.reply.textLabel).getAttribute("aria-invalid")).toBe("true");
    expect(field(fr.reply.textLabel).getAttribute("maxlength")).toBe("5000");
    expect(sent).toEqual([]);
  });

  it.each([
    [422, {}, fr.reply.errors.invalid],
    [404, {}, fr.reply.errors.gone],
    [429, { retry_after_s: 1500 }, fr.reply.errors.limited(25)],
    [503, {}, fr.reply.errors.unavailable],
    [500, {}, fr.reply.errors.other],
  ])("tells its refusals apart (%i %o)", async (status, extra, message) => {
    stubFetch(() => problem(status, extra));
    show();

    fill();
    send();

    expect((await screen.findByRole("alert")).textContent).toBe(message);
    // What was typed is kept.
    const text = screen.getByRole("textbox", { name: fr.reply.textLabel });
    expect((text as HTMLTextAreaElement).value).toBe(TEXT);
  });

  it.each(["", "?parole=pas-un-identifiant", `?passage=${STATEMENT_ID}`])(
    "without a statement to reply to, says where to start (%s)",
    (query) => {
      const sent = stubFetch(received(true));
      show(query);

      expect(screen.getByText(fr.reply.noTarget)).toBeDefined();
      expect(screen.getByRole("link", { name: fr.reply.start }).getAttribute("href")).toBe(
        "/recherche",
      );
      expect(screen.queryByRole("button", { name: fr.reply.submit })).toBeNull();
      expect(sent).toEqual([]);
    },
  );

  it("moves the keyboard to the receipt once the request is sent", async () => {
    stubFetch(received(true));
    show();

    fill();
    send();

    const receipt = await screen.findByRole("status");
    expect(document.activeElement).toBe(receipt);
  });

  it("says that every field is required, and moves the keyboard to the one it refuses", () => {
    stubFetch(received(true));
    show();

    expect(screen.getByText(fr.reply.required)).toBeDefined();
    send();
    expect(document.activeElement).toBe(screen.getByRole("textbox", { name: fr.reply.nameLabel }));

    type(fr.reply.nameLabel, "Personne A");
    send();
    expect(document.activeElement).toBe(
      screen.getByRole("radio", { name: fr.reply.capacities.person }),
    );
  });
});
