import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Activity } from "react";
import { hydrateRoot, type Root } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SearchForm } from "@/components/search-form";
import { fr } from "@/i18n/fr";
import { HYPOTHESIS, json, PERSON, PERSON_ID, problem, QUERY_ID } from "../support/fixtures";
import { stubFetch, type Sent } from "../support/fetch";

const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  push.mockReset();
});

const SEARCHED = {
  query_id: QUERY_ID,
  stream_url: `/v1/claims/${QUERY_ID}/stream`,
  result_url: `/v1/claims/${QUERY_ID}`,
  method_version: "0123456789ab",
};

/** An API that knows one person and answers a search with `search`. */
function api(search: () => Response = () => json(SEARCHED, 202)): Sent[] {
  return stubFetch((request) =>
    request.url.includes("/v1/persons") ? json({ persons: [PERSON] }) : search(),
  );
}

async function choosePerson(): Promise<void> {
  fireEvent.change(screen.getByRole("combobox", { name: fr.search.personLabel }), {
    target: { value: "pers" },
  });
  fireEvent.click(await screen.findByRole("option"));
}

function typeHypothesis(text: string): void {
  fireEvent.change(screen.getByRole("textbox", { name: fr.search.hypothesisLabel }), {
    target: { value: text },
  });
}

function submit(): void {
  fireEvent.click(screen.getByRole("button", { name: fr.search.submit }));
}

function searches(sent: Sent[]): Sent[] {
  return sent.filter((request) => request.method === "POST");
}

describe("SearchForm", () => {
  it("refuses a search without a person", () => {
    const sent = api();
    render(<SearchForm />);

    typeHypothesis(HYPOTHESIS);
    submit();

    expect(screen.getByRole("alert").textContent).toBe(fr.search.errors.person);
    expect(searches(sent)).toEqual([]);
    expect(
      screen.getByRole("combobox", { name: fr.search.personLabel }).getAttribute("aria-invalid"),
    ).toBe("true");
  });

  it.each(["", "ab", "  a  "])("refuses a hypothesis too short: %j", async (text) => {
    const sent = api();
    render(<SearchForm />);

    await choosePerson();
    typeHypothesis(text);
    submit();

    expect(screen.getByRole("alert").textContent).toBe(fr.search.errors.hypothesis(3, 300));
    expect(searches(sent)).toEqual([]);
  });

  // The page is sent built (static): what is typed before its script runs would show in a field
  // the form does not read. The fields take typing only once the form reads them.
  it("takes no typing before its script runs in the browser", async () => {
    api();
    const page = document.createElement("div");
    page.innerHTML = renderToString(<SearchForm />);
    document.body.append(page);
    const fields = () => [
      within(page).getByRole("combobox", { name: fr.search.personLabel }),
      within(page).getByRole("textbox", { name: fr.search.hypothesisLabel }),
      within(page).getByRole("button", { name: fr.search.submit }),
    ];
    try {
      for (const field of fields()) expect(field.matches(":disabled")).toBe(true);

      let root: Root | undefined;
      await act(async () => {
        root = hydrateRoot(page, <SearchForm />);
      });
      for (const field of fields()) expect(field.matches(":disabled")).toBe(false);
      act(() => root?.unmount());
    } finally {
      page.remove();
    }
  });

  it("bounds the hypothesis and counts its characters", () => {
    api();
    render(<SearchForm />);

    typeHypothesis("Une hypothèse");

    const field = screen.getByRole("textbox", { name: fr.search.hypothesisLabel });
    expect(field.getAttribute("maxlength")).toBe("300");
    expect(screen.getByText(fr.search.hypothesisCount(13, 300))).toBeDefined();
  });

  // S36: an example shows what a hypothesis is; the reader still chooses when to search.
  it("an example fills the hypothesis and sends nothing", () => {
    const sent = api();
    render(<SearchForm />);
    const examples = within(screen.getByRole("group", { name: fr.search.examplesLabel }));

    expect(examples.getAllByRole("button").map((button) => button.textContent)).toEqual(
      fr.search.examples,
    );
    fireEvent.click(examples.getByRole("button", { name: fr.search.examples[1] }));

    const field = screen.getByRole("textbox", { name: fr.search.hypothesisLabel });
    expect((field as HTMLTextAreaElement).value).toBe(fr.search.examples[1]);
    expect(sent).toEqual([]);
    expect(push).not.toHaveBeenCalled();
  });

  it("a search goes to its result page", async () => {
    const sent = api();
    render(<SearchForm />);

    await choosePerson();
    typeHypothesis(`  ${HYPOTHESIS} `);
    submit();

    await waitFor(() => expect(push).toHaveBeenCalledWith(`/recherche/${QUERY_ID}`));
    expect(searches(sent)).toHaveLength(1);
    expect(searches(sent)[0]?.body).toMatchObject({ person_id: PERSON_ID, hypothesis: HYPOTHESIS });
  });

  // Next keeps the page of the form, hidden, while the result is read (cacheComponents), and
  // shows the same one again when the reader comes back to it.
  it.each([
    [false, false],
    [true, true],
  ])(
    "leaves out the contributions that could not be checked, unless asked (asked: %s)",
    async (asked, included) => {
      const sent = api();
      render(<SearchForm />);
      const include = screen.getByRole("checkbox", { name: fr.search.includeUnverifiable });

      expect((include as HTMLInputElement).checked).toBe(false);
      if (asked) fireEvent.click(include);
      await choosePerson();
      typeHypothesis(HYPOTHESIS);
      submit();

      await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
      expect(searches(sent)[0]?.body).toMatchObject({
        filters: { include_unverifiable: included },
      });
    },
  );

  it("is ready for another search when the reader comes back to it", async () => {
    const sent = api();
    const page = (mode: "visible" | "hidden") => (
      <Activity mode={mode}>
        <SearchForm />
      </Activity>
    );
    const { rerender } = render(page("visible"));

    await choosePerson();
    typeHypothesis(HYPOTHESIS);
    submit();
    await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
    // Until the result page is there, the form stays busy: no second search by a second click.
    expect(screen.getByRole("button", { name: fr.search.submitting })).toBeDefined();
    rerender(page("hidden"));
    rerender(page("visible"));

    expect(
      screen.getByRole("button", { name: fr.search.submit }).getAttribute("aria-disabled"),
    ).toBe("false");
    // What was typed is still there, and can be searched again.
    const hypothesis = screen.getByRole("textbox", { name: fr.search.hypothesisLabel });
    expect((hypothesis as HTMLTextAreaElement).value).toBe(HYPOTHESIS);
    submit();
    await waitFor(() => expect(push).toHaveBeenCalledTimes(2));
    expect(searches(sent)).toHaveLength(2);
  });

  it("does not send a search twice while it is being recorded", async () => {
    let answer: (response: Response) => void = () => {};
    const sent = stubFetch((request) =>
      request.url.includes("/v1/persons")
        ? json({ persons: [PERSON] })
        : new Promise<Response>((resolve) => (answer = resolve)),
    );
    render(<SearchForm />);

    await choosePerson();
    typeHypothesis(HYPOTHESIS);
    submit();
    const busy = await screen.findByRole("button", { name: fr.search.submitting });
    fireEvent.click(busy);
    answer(json(SEARCHED, 202));

    await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
    expect(searches(sent)).toHaveLength(1);
  });

  it.each([
    [() => problem(429, { retry_after_s: 125 }), fr.search.errors.rateLimited(3)],
    [() => problem(429, { retry_after_s: 30 }), fr.search.errors.rateLimited(1)],
    [() => problem(503), fr.search.errors.unavailable],
    [() => problem(404), fr.search.errors.personGone],
    [() => problem(422), fr.search.errors.invalid],
    [() => problem(500), fr.search.errors.network],
  ])("a refusal says what to do", async (answer, message) => {
    api(answer);
    render(<SearchForm />);

    await choosePerson();
    typeHypothesis(HYPOTHESIS);
    submit();

    expect((await screen.findByRole("alert")).textContent).toBe(message);
    expect(push).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: fr.search.submit })).toBeDefined(); // can try again
  });
});

describe("a search opened from a profile", () => {
  afterEach(() => window.history.replaceState({}, "", "/"));

  const field = () =>
    screen.getByRole("combobox", { name: fr.search.personLabel }) as HTMLInputElement;

  it("starts with the person of the address chosen", async () => {
    window.history.replaceState({}, "", `/?personne=${PERSON_ID}`);
    const sent = stubFetch((request) =>
      request.url.endsWith(`/v1/persons/${PERSON_ID}`) ? json(PERSON) : json(SEARCHED, 202),
    );
    render(<SearchForm />);

    await waitFor(() => expect(field().value).toBe("Personne A"));
    typeHypothesis(HYPOTHESIS);
    submit();

    await waitFor(() => expect(push).toHaveBeenCalledWith(`/recherche/${QUERY_ID}`));
    expect(searches(sent).map((request) => request.body)).toMatchObject([
      { person_id: PERSON_ID, hypothesis: HYPOTHESIS },
    ]);
  });

  it("leaves the field empty for a person the API does not know", async () => {
    window.history.replaceState({}, "", "/?personne=inconnue");
    const sent = stubFetch(() => problem(404));
    render(<SearchForm />);

    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]!.url).toBe("http://api.test/v1/persons/inconnue");
    expect(field().value).toBe("");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("asks for no person without one in the address", () => {
    const sent = api();
    render(<SearchForm />);

    expect(sent).toEqual([]);
    expect(field().value).toBe("");
  });
});
