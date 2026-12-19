import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ContributionWizard } from "@/components/contribution-wizard";
import { fr } from "@/i18n/fr";
import { forgetSession, setSession } from "@/lib/session";
import {
  CONTRIBUTION_ID,
  json,
  PAGE_URL,
  PERSON,
  PERSON_ID,
  problem,
  statementContribution,
  TWEET_URL,
} from "../support/fixtures";
import { stubFetch, type Sent } from "../support/fetch";

const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const TERMS = "2026-12-18";
const WORDS = "Les petites pensions doivent suivre les prix, chaque année.";
const { wizard } = fr.contribution;

beforeEach(() => setSession({ handle: "camille-temoin", roles: [] }));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  forgetSession();
  push.mockReset();
});

/**
 * An API that knows one person and answers each proposal with the next of `answers` (a
 * contribution stored, by default).
 */
function api(...answers: Response[]): Sent[] {
  return stubFetch((request) => {
    if (request.url.includes("/v1/persons?")) return json({ persons: [PERSON] });
    if (request.url.endsWith("/v1/account/terms")) return new Response(null, { status: 204 });
    return answers.shift() ?? json(statementContribution(), 201);
  });
}

function proposals(sent: Sent[]): Sent[] {
  return sent.filter((request) => request.url.endsWith("/v1/contributions"));
}

function type(name: string, value: string): void {
  fireEvent.change(screen.getByRole("textbox", { name }), { target: { value } });
}

function choose(name: string, value: string): void {
  fireEvent.change(screen.getByRole("combobox", { name }), { target: { value } });
}

function press(name: string): void {
  fireEvent.click(screen.getByRole("button", { name }));
}

async function choosePerson(): Promise<void> {
  fireEvent.change(screen.getByRole("combobox", { name: wizard.personLabel }), {
    target: { value: "pers" },
  });
  fireEvent.click(await screen.findByRole("option"));
}

/** Step 1 with a page of a newspaper, step 2 with the words: the person is left to choose. */
function upToThePerson(): void {
  type(wizard.urlLabel, PAGE_URL);
  choose(wizard.kindLabel, "press_article");
  press(wizard.next);
  type(wizard.textLabel, WORDS);
  type(wizard.dateLabel, "2026-12-01");
  press(wizard.next);
}

describe("ContributionWizard", () => {
  it("asks for the address of the source first", () => {
    const sent = api();
    render(<ContributionWizard termsVersion={TERMS} />);

    expect(screen.getByRole("heading", { name: wizard.steps.source }).tagName).toBe("H2");
    press(wizard.next);

    expect(screen.getByRole("alert").textContent).toBe(wizard.errors.url);
    expect(
      screen.getByRole("textbox", { name: wizard.urlLabel }).getAttribute("aria-invalid"),
    ).toBe("true");
    expect(screen.queryByRole("heading", { name: wizard.steps.words })).toBeNull();
    expect(proposals(sent)).toEqual([]);
  });

  it("sends exactly what was typed, after a summary, then opens the contribution", async () => {
    const sent = api();
    render(<ContributionWizard termsVersion={TERMS} />);

    upToThePerson();
    await choosePerson();
    const summary = screen.getByRole("region", { name: wizard.summary });
    expect(summary.textContent).toContain(PAGE_URL);
    expect(summary.textContent).toContain(WORDS);
    expect(summary.textContent).toContain("Personne A");
    expect(summary.textContent).toContain("1er décembre 2026");
    press(wizard.submit);

    await waitFor(() =>
      expect(push).toHaveBeenCalledWith(`/compte/contributions/${CONTRIBUTION_ID}`),
    );
    expect(proposals(sent).map((request) => request.body)).toEqual([
      {
        kind: "add_statement",
        version: 1,
        person_id: PERSON_ID,
        text: WORDS,
        language: "fr",
        spoken_at: "2026-12-01",
        source: { url: PAGE_URL, kind: "press_article" },
        timestamp: null,
      },
    ]);
  });

  it("takes the address of a tweet as a tweet: no kind, no date, no moment", async () => {
    const sent = api();
    render(<ContributionWizard termsVersion={TERMS} />);

    type(wizard.urlLabel, TWEET_URL);
    expect(screen.queryByRole("combobox", { name: wizard.kindLabel })).toBeNull();
    expect(screen.getByText(wizard.tweet)).toBeTruthy();
    press(wizard.next);
    expect(screen.queryByRole("textbox", { name: wizard.dateLabel })).toBeNull();
    expect(screen.queryByRole("textbox", { name: wizard.startLabel })).toBeNull();
    type(wizard.textLabel, WORDS);
    press(wizard.next);
    await choosePerson();
    press(wizard.submit);

    await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
    expect(proposals(sent)[0]?.body).toMatchObject({
      source: { url: TWEET_URL, kind: "social_post" },
      spoken_at: null,
      timestamp: null,
    });
  });

  it("asks for the moment of an audio or a video, in minutes and seconds", async () => {
    const sent = api();
    render(<ContributionWizard termsVersion={TERMS} />);

    type(wizard.urlLabel, "https://radio.example/emission");
    choose(wizard.kindLabel, "audio");
    press(wizard.next);
    type(wizard.textLabel, WORDS);
    type(wizard.startLabel, "1:5");
    type(wizard.endLabel, "1:20");
    press(wizard.next);
    expect(screen.getByRole("alert").textContent).toBe(wizard.errors.moment);
    expect(
      screen.getByRole("textbox", { name: wizard.startLabel }).getAttribute("aria-invalid"),
    ).toBe("true");
    type(wizard.startLabel, "1:05");
    press(wizard.next);
    await choosePerson();
    expect(screen.getByRole("region", { name: wizard.summary }).textContent).toContain(
      "1:05 – 1:20",
    );
    press(wizard.submit);

    await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
    expect(proposals(sent)[0]?.body).toMatchObject({
      source: { kind: "audio" },
      timestamp: { start_ms: 65_000, end_ms: 80_000 },
    });
  });

  it("refuses a date that is not a year, a month or a day", () => {
    api();
    render(<ContributionWizard termsVersion={TERMS} />);

    type(wizard.urlLabel, PAGE_URL);
    choose(wizard.kindLabel, "press_article");
    press(wizard.next);
    type(wizard.textLabel, WORDS);
    type(wizard.dateLabel, "01/12/2026");
    press(wizard.next);

    expect(screen.getByRole("alert").textContent).toBe(wizard.errors.date);
    expect(screen.getByRole("heading", { name: wizard.steps.words })).toBeTruthy();
  });

  it("says a refusal of the API in French at its field, back on its step", async () => {
    api(
      problem(422, {
        errors: [{ loc: ["body", "source", "url"], msg: "not public", type: "not_public" }],
      }),
    );
    render(<ContributionWizard termsVersion={TERMS} />);

    upToThePerson();
    await choosePerson();
    press(wizard.submit);

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe(fr.contribution.refusals.not_public);
    expect(screen.getByRole("heading", { name: wizard.steps.source })).toBeTruthy();
    const url = screen.getByRole("textbox", { name: wizard.urlLabel });
    expect(url.getAttribute("aria-invalid")).toBe("true");
    expect(url.getAttribute("aria-describedby")).toContain(alert.id);
    expect(document.activeElement).toBe(url);
    expect(push).not.toHaveBeenCalled();
  });

  it("asks to accept the new CGU, then sends the proposal again", async () => {
    const sent = api(
      problem(409, {
        errors: [{ loc: ["body", "terms_version"], msg: "outdated", type: "outdated" }],
      }),
    );
    render(<ContributionWizard termsVersion={TERMS} />);

    upToThePerson();
    await choosePerson();
    press(wizard.submit);
    const accept = await screen.findByRole("checkbox", { name: wizard.terms.accept });
    expect(screen.getByRole("link", { name: wizard.terms.read }).getAttribute("href")).toBe(
      "/cgu#contribuer",
    );
    press(wizard.submit);
    expect(screen.getByRole("alert").textContent).toBe(wizard.terms.required);
    fireEvent.click(accept);
    press(wizard.submit);

    await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
    expect(sent.filter((request) => request.method === "POST").map((r) => r.url)).toEqual([
      "http://api.test/v1/contributions",
      "http://api.test/v1/account/terms",
      "http://api.test/v1/contributions",
    ]);
    expect(sent.find((request) => request.url.endsWith("/terms"))?.body).toEqual({
      terms_version: TERMS,
    });
  });

  it.each([
    [problem(429, { retry_after_s: 7200 }), wizard.errors.limited(120)],
    [problem(503), wizard.errors.unavailable],
    [problem(403), wizard.errors.notAContributor],
    [new Response("boom", { status: 500 }), wizard.errors.other],
  ])("says what to do when the proposal is not taken (%#)", async (answer, message) => {
    api(answer);
    render(<ContributionWizard termsVersion={TERMS} />);

    upToThePerson();
    await choosePerson();
    press(wizard.submit);

    expect((await screen.findByRole("alert")).textContent).toBe(message);
    expect(push).not.toHaveBeenCalled();
  });

  it("sends a proposal once, even when pressed again while the next page opens", async () => {
    const sent = api();
    render(<ContributionWizard termsVersion={TERMS} />);

    upToThePerson();
    await choosePerson();
    press(wizard.submit);
    await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
    press(wizard.sending);
    await act(() => Promise.resolve());

    expect(proposals(sent)).toHaveLength(1);
  });

  it("keeps what was typed when the session is lost, and says how to sign in again", () => {
    api();
    render(<ContributionWizard termsVersion={TERMS} />);
    type(wizard.urlLabel, PAGE_URL);

    act(() => setSession(null));

    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain(wizard.sessionLost);
    const signIn = within(alert).getByRole("link", { name: wizard.signInNewTab });
    expect(signIn.getAttribute("href")).toBe("/connexion");
    expect(signIn.getAttribute("target")).toBe("_blank");
    const url = () => screen.getByRole<HTMLInputElement>("textbox", { name: wizard.urlLabel });
    expect(url().value).toBe(PAGE_URL);

    // Signed in again in the other tab: the page asks once it is back in view.
    act(() => setSession({ handle: "camille-temoin", roles: [] }));

    expect(screen.queryByRole("alert")).toBeNull();
    expect(url().value).toBe(PAGE_URL);
  });

  it("asks to sign in first", async () => {
    forgetSession();
    stubFetch(() => json({ account: null }));
    render(<ContributionWizard termsVersion={TERMS} />);

    expect(
      (await screen.findByRole("link", { name: fr.account.nav.signIn })).getAttribute("href"),
    ).toBe("/connexion");
    expect(screen.getByText(wizard.signedOut)).toBeTruthy();
    expect(screen.queryByRole("textbox", { name: wizard.urlLabel })).toBeNull();
  });

  it("links to the proposal of a person the site does not show", async () => {
    api();
    render(<ContributionWizard termsVersion={TERMS} />);

    upToThePerson();

    expect(screen.getByRole("link", { name: wizard.proposePerson }).getAttribute("href")).toBe(
      "/contribuer/personne",
    );
  });
});
