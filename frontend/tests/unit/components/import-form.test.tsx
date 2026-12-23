import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { IMPORT_MAX_BYTES, ImportForm } from "@/components/import-form";
import { fr } from "@/i18n/fr";
import { forgetSession } from "@/lib/session";
import { BATCH_ID, json, problem } from "../support/fixtures";
import { stubFetch, type Sent } from "../support/fetch";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const { importer: words } = fr;
const TERMS = "2026-12-23";
const IMPORTER = { handle: "sacha-lot", roles: ["importer"] };
// A byte order mark, an entry, and a byte UTF-8 never holds: the browser sends them as they are,
// and the API, which reads them as the command line does, refuses what it must.
const BYTES = new Uint8Array([0xef, 0xbb, 0xbf, 0x7b, 0x7d, 0x0a, 0xff]);

beforeEach(() => push.mockReset());
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  forgetSession();
});

/** The API: the session of `account`, then `answer` for the rest. */
function api(answer: (request: Sent) => Response | Promise<Response>, account = IMPORTER): Sent[] {
  return stubFetch((request) =>
    request.url.endsWith("/v1/auth/session") ? json({ account }) : answer(request),
  );
}

const uploads = (sent: Sent[]) => sent.filter((request) => request.url.includes("/v1/imports"));

function file(bytes: BlobPart = BYTES, name = "propos.jsonl"): File {
  return new File([bytes], name, { type: "application/x-ndjson" });
}

/** Choose a licence, tick the declaration, pick `chosen`, and send. */
async function send(chosen: File = file()): Promise<void> {
  fireEvent.change(await screen.findByRole("combobox", { name: words.licenceLabel }), {
    target: { value: "cc-by-4.0" },
  });
  fireEvent.click(screen.getByRole("checkbox", { name: words.declaration }));
  fireEvent.change(screen.getByLabelText(words.fileLabel), { target: { files: [chosen] } });
  fireEvent.click(screen.getByRole("button", { name: words.submit }));
}

describe("ImportForm", () => {
  // S37-a72: the file goes as its bytes, never decoded, with the licence; then its batch opens.
  it("sends the file's bytes unchanged with the licence, then opens the batch", async () => {
    const chosen = file();
    const sent = api(() => json({ id: BATCH_ID, entries: 1, skipped: [] }, 201));
    render(<ImportForm termsVersion={TERMS} />);

    await send(chosen);

    await vi.waitFor(() => expect(push).toHaveBeenCalledWith(`/compte/contributions/${BATCH_ID}`));
    const [upload] = uploads(sent);
    expect(upload?.method).toBe("POST");
    expect(upload?.url).toBe("http://api.test/v1/imports?licence=cc-by-4.0");
    expect(upload?.contentType).toBe("application/x-ndjson");
    expect(upload?.raw).toBe(chosen);
    expect(new Uint8Array(await (upload?.raw as File).arrayBuffer())).toEqual(BYTES);
  });

  // S37-a73: the report of a refused file, line by line, in words; the keyboard goes to it.
  it("shows the report of a refused file in words, and takes the keyboard to it", async () => {
    api(() =>
      problem(422, {
        errors: [
          { loc: ["body"], msg: "x", type: "byte_order_mark" },
          { loc: ["body", 3, "source", "url"], msg: "x", type: "x_address" },
          { loc: ["body", 7], msg: "x", type: "a_code_not_known_yet" },
          { loc: ["body"], msg: "x", type: "too_many_errors" },
        ],
      }),
    );
    render(<ImportForm termsVersion={TERMS} />);

    await send();

    const title = await screen.findByRole("heading", { name: words.report.title });
    expect(document.activeElement).toBe(title);
    const report = screen.getByRole("list", { name: words.report.title });
    expect(
      within(report)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual([
      `${words.report.whole}${fr.separator}${words.report.codes.byte_order_mark}`,
      `${words.report.field(3, "source.url")}${fr.separator}${words.report.codes.x_address}`,
      `${words.report.line(7)}${fr.separator}${words.report.other}`,
    ]);
    expect(screen.getByText(words.report.intro(3))).toBeTruthy();
    expect(screen.getByText(words.report.codes.too_many_errors)).toBeTruthy();
    expect(push).not.toHaveBeenCalled();
  });

  // S37-a74: what the API or the proxy refuses, said in words.
  it("refuses a file over the size before sending it", async () => {
    const sent = api(() => json({ id: BATCH_ID, entries: 1, skipped: [] }, 201));
    render(<ImportForm termsVersion={TERMS} />);

    await send(file(new Uint8Array(IMPORT_MAX_BYTES + 1)));

    expect(await screen.findByText(words.errors.tooLarge(4))).toBeTruthy();
    expect(uploads(sent)).toEqual([]);
  });

  it.each([
    ["the API", () => problem(413)],
    ["the proxy", () => new Response(null, { status: 413 })],
  ])("says a file %s finds too large is too large", async (_, answer) => {
    api(answer);
    render(<ImportForm termsVersion={TERMS} />);

    await send();

    expect(await screen.findByText(words.errors.tooLarge(4))).toBeTruthy();
  });

  it("says how long to wait over the day's limit, and that the role is missing", async () => {
    let refusal = problem(429, { retry_after_s: 600 });
    api(() => refusal);
    render(<ImportForm termsVersion={TERMS} />);

    await send();
    expect(await screen.findByText(words.errors.limited(10))).toBeTruthy();
    refusal = problem(403);
    fireEvent.click(screen.getByRole("button", { name: words.submit }));
    expect(await screen.findByText(words.errors.notAnImporter)).toBeTruthy();
  });

  it("asks for the CGU of this build, then sends the file again", async () => {
    let first = true;
    const sent = api((request) => {
      if (request.url.endsWith("/v1/account/terms")) return new Response(null, { status: 204 });
      if (first) {
        first = false;
        return problem(409, {
          errors: [{ loc: ["body", "terms_version"], msg: "x", type: "outdated" }],
        });
      }
      return json({ id: BATCH_ID, entries: 1, skipped: [] }, 201);
    });
    render(<ImportForm termsVersion={TERMS} />);

    await send();
    const accept = await screen.findByRole("checkbox", {
      name: fr.contribution.wizard.terms.accept,
    });
    fireEvent.click(accept);
    fireEvent.click(screen.getByRole("button", { name: words.submit }));

    await vi.waitFor(() => expect(push).toHaveBeenCalledWith(`/compte/contributions/${BATCH_ID}`));
    const terms = sent.find((request) => request.url.endsWith("/v1/account/terms"));
    expect(terms?.body).toEqual({ terms_version: TERMS });
    expect(uploads(sent)).toHaveLength(2);
  });

  // Review of S37a: the CGU changed again while the box was ticked: the form says so and can be
  // sent again, never stays in its sending state.
  it("says the CGU changed again, and lets the file be sent once more", async () => {
    const sent = api((request) =>
      request.url.endsWith("/v1/account/terms")
        ? problem(409)
        : problem(409, {
            errors: [{ loc: ["body", "terms_version"], msg: "x", type: "outdated" }],
          }),
    );
    render(<ImportForm termsVersion={TERMS} />);

    await send();
    fireEvent.click(
      await screen.findByRole("checkbox", { name: fr.contribution.wizard.terms.accept }),
    );
    fireEvent.click(screen.getByRole("button", { name: words.submit }));

    expect(await screen.findByText(fr.contribution.wizard.terms.stale)).toBeTruthy();
    const button = await screen.findByRole("button", { name: words.submit });
    expect(button.getAttribute("aria-disabled")).toBe("false");
    fireEvent.click(button);
    await vi.waitFor(() =>
      expect(sent.filter((request) => request.url.endsWith("/v1/account/terms"))).toHaveLength(2),
    );
  });

  // S37-a75: one file, one upload; an answer that comes after the page closed changes nothing.
  it("sends the file once, and an answer after the page closed opens nothing", async () => {
    let answer: (response: Response) => void = () => undefined;
    const sent = api(
      () =>
        new Promise<Response>((resolve) => {
          answer = resolve;
        }),
    );
    const { unmount } = render(<ImportForm termsVersion={TERMS} />);

    await send();
    expect(await screen.findByRole("button", { name: words.sending })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: words.sending }));
    unmount();
    await act(async () => answer(json({ id: BATCH_ID, entries: 1, skipped: [] }, 201)));

    expect(uploads(sent)).toHaveLength(1);
    expect(push).not.toHaveBeenCalled();
  });

  it("says what is missing before sending anything", async () => {
    const sent = api(() => json({ id: BATCH_ID, entries: 1, skipped: [] }, 201));
    render(<ImportForm termsVersion={TERMS} />);

    fireEvent.click(await screen.findByRole("button", { name: words.submit }));
    expect(screen.getByText(words.errors.licence)).toBeTruthy();
    fireEvent.change(screen.getByRole("combobox", { name: words.licenceLabel }), {
      target: { value: "etalab-2.0" },
    });
    fireEvent.click(screen.getByRole("button", { name: words.submit }));
    expect(screen.getByText(words.errors.declaration)).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox", { name: words.declaration }));
    fireEvent.click(screen.getByRole("button", { name: words.submit }));
    expect(screen.getByText(words.errors.file)).toBeTruthy();
    expect(uploads(sent)).toEqual([]);
  });

  // S37-a76: an account without the role is told so, and is offered no file to choose.
  it("tells an account without the importer's role before it chooses a file", async () => {
    api(() => problem(500), { handle: "camille-temoin", roles: [] });
    render(<ImportForm termsVersion={TERMS} />);

    expect(await screen.findByText(words.notAnImporter)).toBeTruthy();
    expect(screen.queryByLabelText(words.fileLabel)).toBeNull();
    expect(screen.getByRole("link", { name: words.contributeLink }).getAttribute("href")).toBe(
      "/contribuer",
    );
  });
});
