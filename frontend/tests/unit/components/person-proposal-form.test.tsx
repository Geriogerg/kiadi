import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PersonProposalForm } from "@/components/person-proposal-form";
import { fr } from "@/i18n/fr";
import { forgetSession, setSession } from "@/lib/session";
import { json, PERSON_ID, personContribution, problem } from "../support/fixtures";
import { stubFetch, type Sent } from "../support/fetch";

const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const TERMS = "2026-12-18";
const { personForm: form } = fr.contribution;
const PAGE = "https://commune.example/maire";

beforeEach(() => setSession({ handle: "camille-temoin", roles: [] }));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  forgetSession();
  push.mockReset();
});

/** An API that answers each proposal with the next of `answers` (stored, by default). */
function api(...answers: Response[]): Sent[] {
  return stubFetch((request) => {
    if (request.url.endsWith("/v1/account/terms")) return new Response(null, { status: 204 });
    return answers.shift() ?? json(personContribution(), 201);
  });
}

function proposals(sent: Sent[]): Sent[] {
  return sent.filter((request) => request.url.endsWith("/v1/persons"));
}

function type(name: string, value: string): void {
  fireEvent.change(screen.getByRole("textbox", { name }), { target: { value } });
}

function fill(qid = ""): void {
  type(form.nameLabel, "  Personne B ");
  type(form.roleLabel, "Maire d’une commune fictive.");
  type(form.urlLabel, PAGE);
  type(form.qidLabel, qid);
}

function send(): void {
  fireEvent.click(screen.getByRole("button", { name: form.submit }));
}

describe("PersonProposalForm", () => {
  it("sends the proposed person, then opens the contribution", async () => {
    const sent = api();
    render(<PersonProposalForm termsVersion={TERMS} />);

    fill("q100000002");
    send();

    await waitFor(() =>
      expect(push).toHaveBeenCalledWith(`/compte/contributions/${personContribution().id}`),
    );
    expect(proposals(sent).map((request) => request.body)).toEqual([
      {
        name: "Personne B",
        public_role: "Maire d’une commune fictive.",
        source: { url: PAGE },
        wikidata_qid: "Q100000002",
      },
    ]);
  });

  it("sends no Wikidata id when none is typed", async () => {
    const sent = api();
    render(<PersonProposalForm termsVersion={TERMS} />);

    fill();
    send();

    await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
    expect(proposals(sent)[0]?.body).toMatchObject({ wikidata_qid: null });
  });

  it.each([
    ["name", form.errors.name],
    ["qid", form.errors.qid],
  ] as const)("checks the field %s before sending", (field, message) => {
    const sent = api();
    render(<PersonProposalForm termsVersion={TERMS} />);

    fill("42");
    if (field === "name") type(form.nameLabel, "   ");
    send();

    expect(screen.getByRole("alert").textContent).toBe(message);
    const label = field === "name" ? form.nameLabel : form.qidLabel;
    expect(screen.getByRole("textbox", { name: label }).getAttribute("aria-invalid")).toBe("true");
    expect(proposals(sent)).toEqual([]);
  });

  it("links to the person the site already shows", async () => {
    api(
      problem(409, {
        errors: [{ loc: ["body", "wikidata_qid"], msg: "known", type: "known" }],
        existing_id: PERSON_ID,
      }),
    );
    render(<PersonProposalForm termsVersion={TERMS} />);

    fill("Q100000001");
    send();

    expect((await screen.findByRole("alert")).textContent).toContain(form.known);
    expect(screen.getByRole("link", { name: form.knownLink }).getAttribute("href")).toBe(
      `/personne/${PERSON_ID}`,
    );
    expect(push).not.toHaveBeenCalled();
  });

  it("says a refusal of the API in French at its field", async () => {
    api(
      problem(422, {
        errors: [{ loc: ["body", "source", "url"], msg: "not public", type: "not_public" }],
      }),
    );
    render(<PersonProposalForm termsVersion={TERMS} />);

    fill();
    send();

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe(fr.contribution.refusals.not_public);
    const url = screen.getByRole("textbox", { name: form.urlLabel });
    expect(url.getAttribute("aria-invalid")).toBe("true");
    expect(document.activeElement).toBe(url);
  });

  it("asks to accept the new CGU, then sends the proposal again", async () => {
    const sent = api(
      problem(409, {
        errors: [{ loc: ["body", "terms_version"], msg: "outdated", type: "outdated" }],
      }),
    );
    render(<PersonProposalForm termsVersion={TERMS} />);

    fill();
    send();
    fireEvent.click(
      await screen.findByRole("checkbox", { name: fr.contribution.wizard.terms.accept }),
    );
    // The form has no step heading: the CGU are a section right under the page's title.
    expect(screen.getByRole("heading", { name: fr.contribution.wizard.terms.title }).tagName).toBe(
      "H2",
    );
    send();

    await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
    expect(sent.map((request) => request.url)).toEqual([
      "http://api.test/v1/persons",
      "http://api.test/v1/account/terms",
      "http://api.test/v1/persons",
    ]);
  });

  it("sends a proposal once, even when pressed again while the next page opens", async () => {
    const sent = api();
    render(<PersonProposalForm termsVersion={TERMS} />);

    fill();
    send();
    await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole("button", { name: form.sending }));
    await act(() => Promise.resolve());

    expect(proposals(sent)).toHaveLength(1);
  });

  it("keeps what was typed when the session has ended, and says how to sign in again", async () => {
    api(problem(401));
    render(<PersonProposalForm termsVersion={TERMS} />);

    fill();
    send();

    expect((await screen.findByRole("alert")).textContent).toContain(
      fr.contribution.wizard.sessionLost,
    );
    expect(screen.getByRole<HTMLInputElement>("textbox", { name: form.urlLabel }).value).toBe(PAGE);
  });

  it("says when to come back after the daily limit", async () => {
    api(problem(429, { retry_after_s: 600 }));
    render(<PersonProposalForm termsVersion={TERMS} />);

    fill();
    send();

    expect((await screen.findByRole("alert")).textContent).toBe(
      fr.contribution.wizard.errors.limited(10),
    );
  });

  it("asks to sign in first", async () => {
    forgetSession();
    stubFetch(() => json({ account: null }));
    render(<PersonProposalForm termsVersion={TERMS} />);

    expect(await screen.findByText(form.signedOut)).toBeTruthy();
    expect(screen.queryByRole("textbox", { name: form.nameLabel })).toBeNull();
  });
});
