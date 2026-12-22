import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { StrictMode } from "react";
import { renderToStaticMarkup, renderToString } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { isAccountEmail, isReservedHandle } from "@/components/account-common";
import { AccountNav, ContributeNav } from "@/components/account-nav";
import { AccountPanel } from "@/components/account-panel";
import { LinkLanding } from "@/components/link-landing";
import { LoginForm } from "@/components/login-form";
import { SignUpForm } from "@/components/sign-up-form";
import { fr } from "@/i18n/fr";
import { forgetSession, setSession, useSession } from "@/lib/session";
import { json, problem } from "../support/fixtures";
import { stubFetch } from "../support/fetch";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const TERMS = "2026-12-16";
const EMAIL = "camille.temoin@example.org";
const HANDLE = "camille-temoin";
const ACCOUNT = { handle: HANDLE, roles: [] };
const TOKEN = "a".repeat(43);
const DETAILS = {
  handle: HANDLE,
  email: EMAIL,
  created_at: "2026-12-16T09:30:00Z",
  roles: [],
  terms_version: TERMS,
  public_profile: true,
};

beforeEach(() => push.mockReset());
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  forgetSession();
  window.history.replaceState(null, "", "/");
});

function type(name: string, value: string): void {
  fireEvent.change(screen.getByRole("textbox", { name }), { target: { value } });
}

function press(name: string): void {
  fireEvent.click(screen.getByRole("button", { name }));
}

function SessionProbe() {
  const session = useSession();
  return <output>{session.status}</output>;
}

describe("AccountNav", () => {
  it("asks who is signed in, then offers to sign in", async () => {
    const sent = stubFetch(() => json({ account: null }));
    render(<AccountNav />);

    const link = await screen.findByRole("link", { name: fr.account.nav.signIn });
    expect(link.getAttribute("href")).toBe("/connexion");
    expect(sent.map((request) => request.url)).toEqual(["http://api.test/v1/auth/session"]);
  });

  it("names the account signed in, with a link to it", async () => {
    stubFetch(() => json({ account: ACCOUNT }));
    render(<AccountNav />);

    const link = await screen.findByRole("link", { name: fr.account.nav.accountLabel(HANDLE) });
    expect(link.textContent).toBe(`@${HANDLE}`);
    expect(link.getAttribute("href")).toBe("/compte");
    // WCAG 2.5.3: the name a screen reader says starts with the text shown, outside parentheses.
    expect(link.getAttribute("aria-label")).toMatch(new RegExp(`^@${HANDLE}[^)]*$`));
  });

  // S25: a moderator decides the contributions, and proposes none (an admin account is refused).
  it("links a moderator to the moderation, and does not offer them to contribute", async () => {
    stubFetch(() => json({ account: { handle: "moderation-a", roles: ["moderator"] } }));
    render(
      <>
        <ContributeNav />
        <AccountNav />
      </>,
    );

    const link = await screen.findByRole("link", { name: fr.account.nav.moderation });
    expect(link.getAttribute("href")).toBe("/moderation");
    expect(screen.queryByRole("link", { name: fr.nav.contribute })).toBeNull();
  });

  it("offers a contributor to contribute, and no moderation", async () => {
    stubFetch(() => json({ account: ACCOUNT }));
    render(
      <>
        <ContributeNav />
        <AccountNav />
      </>,
    );

    await screen.findByRole("link", { name: fr.account.nav.accountLabel(HANDLE) });
    expect(screen.getByRole("link", { name: fr.nav.contribute }).getAttribute("href")).toBe(
      "/contribuer",
    );
    expect(screen.queryByRole("link", { name: fr.account.nav.moderation })).toBeNull();
  });

  // S37-a77: an importer's header links to the upload of a file; nobody else's does.
  it("offers an importer to send a file of entries, and no one else", async () => {
    const header = (
      <>
        <ContributeNav />
        <AccountNav />
      </>
    );
    stubFetch(() => json({ account: { handle: HANDLE, roles: ["importer"] } }));
    render(header);

    const upload = await screen.findByRole("link", { name: fr.nav.importBatch });
    expect(upload.getAttribute("href")).toBe("/importer");
    expect(screen.getByRole("link", { name: fr.nav.contribute })).toBeTruthy();
    cleanup();
    forgetSession();
    stubFetch(() => json({ account: ACCOUNT }));
    render(header);
    await screen.findByRole("link", { name: fr.account.nav.accountLabel(HANDLE) });
    expect(screen.queryByRole("link", { name: fr.nav.importBatch })).toBeNull();
  });

  it("offers to contribute before the browser knows who is signed in", () => {
    expect(renderToStaticMarkup(<ContributeNav />)).toContain('href="/contribuer"');
  });

  it("shows nothing before the browser knows", () => {
    expect(renderToStaticMarkup(<AccountNav />)).toBe("");
  });
});

// The forms are made in the browser, as the report form is: a browser that runs no script
// gets the notice, not a form that would only reload its page.
describe("the account forms on the server", () => {
  it.each([
    ["SignUpForm", <SignUpForm key="sign-up" termsVersion={TERMS} />],
    ["LoginForm", <LoginForm key="login" />],
    ["AccountPanel", <AccountPanel key="account" />],
  ])("%s sends the notice in place of the form", (_, form) => {
    const html = renderToStaticMarkup(form);

    expect(html).toContain(fr.intake.noScript);
    expect(html).not.toContain("<form");
  });
});

describe("SignUpForm", () => {
  function fill(email = EMAIL, handle = HANDLE, accept = true): void {
    type(fr.account.emailLabel, email);
    type(fr.account.signUp.handleLabel, handle);
    if (accept) fireEvent.click(screen.getByRole("checkbox", { name: fr.account.signUp.terms }));
  }

  it("sends the address, the handle and the version of the CGU it shows, then says the link left", async () => {
    const sent = stubFetch(() => json({ valid_for_s: 900 }, 202));
    render(<SignUpForm termsVersion={TERMS} />);

    fill(` ${EMAIL} `, " Camille-Temoin ");
    press(fr.account.signUp.submit);

    expect((await screen.findByRole("status")).textContent).toBe(fr.account.sent(15));
    expect(sent).toEqual([
      {
        url: "http://api.test/v1/auth/sign-up",
        method: "POST",
        body: { email: EMAIL, handle: HANDLE, terms_version: TERMS },
      },
    ]);
  });

  it("links to the CGU and to what the site keeps of an account", () => {
    render(<SignUpForm termsVersion={TERMS} />);

    expect(
      screen.getByRole("link", { name: fr.account.signUp.termsLink }).getAttribute("href"),
    ).toBe("/cgu");
    expect(screen.getByRole("link", { name: fr.account.privacy }).getAttribute("href")).toBe(
      "/confidentialite#compte",
    );
  });

  it.each([
    ["an address with an accent", "camille@exémple.org", HANDLE, true, fr.account.errors.email],
    ["no address", "pas-une-adresse", HANDLE, true, fr.account.errors.email],
    ["a short handle", EMAIL, "c", true, fr.account.signUp.errors.handle],
    ["a handle with a space", EMAIL, "camille temoin", true, fr.account.signUp.errors.handle],
    ["a handle of the site", EMAIL, " Admin ", true, fr.account.signUp.errors.reserved],
    [
      "the handle of a deleted account",
      EMAIL,
      "deleted-user-0a1b2c",
      true,
      fr.account.signUp.errors.reserved,
    ],
    ["the CGU not accepted", EMAIL, HANDLE, false, fr.account.signUp.errors.terms],
  ])("refuses %s before sending anything", (_, email, handle, accept, message) => {
    const sent = stubFetch(() => json({ valid_for_s: 900 }, 202));
    render(<SignUpForm termsVersion={TERMS} />);

    fill(email, handle, accept);
    press(fr.account.signUp.submit);

    expect(screen.getByRole("alert").textContent).toBe(message);
    expect(sent).toEqual([]);
  });

  it.each([
    [
      problem(409, { errors: [{ loc: ["body", "handle"], msg: "taken", type: "taken" }] }),
      fr.account.signUp.errors.taken,
    ],
    [
      problem(409, { errors: [{ loc: ["body", "terms_version"], msg: "stale", type: "stale" }] }),
      fr.account.signUp.errors.stale,
    ],
    [problem(429, { retry_after_s: 600 }), fr.account.errors.limited(10)],
    [problem(503), fr.account.errors.unavailable],
    [problem(422), fr.account.errors.invalid],
  ])("says why the API refused it (%#)", async (answer, message) => {
    stubFetch(() => answer);
    render(<SignUpForm termsVersion={TERMS} />);

    fill();
    press(fr.account.signUp.submit);

    expect((await screen.findByRole("alert")).textContent).toBe(message);
  });
});

describe("LoginForm", () => {
  it("sends the address and says a link left, whatever the address", async () => {
    const sent = stubFetch(() => json({ valid_for_s: 900 }, 202));
    render(<LoginForm />);

    type(fr.account.emailLabel, EMAIL);
    press(fr.account.login.submit);

    expect((await screen.findByRole("status")).textContent).toBe(fr.account.sent(15));
    expect(sent.map((request) => request.body)).toEqual([{ email: EMAIL }]);
  });

  it.each(["camille@exémple.org", "camille@localhost"])(
    "refuses an address that cannot be an account's (%s)",
    (email) => {
      const sent = stubFetch(() => json({ valid_for_s: 900 }, 202));
      render(<LoginForm />);

      type(fr.account.emailLabel, email);
      press(fr.account.login.submit);

      expect(screen.getByRole("alert").textContent).toBe(fr.account.errors.email);
      expect(sent).toEqual([]);
    },
  );

  // The form has one field: what the API refuses is the address, said on its field.
  it("says a refusal of the API is about the address", async () => {
    stubFetch(() => problem(422));
    render(<LoginForm />);

    type(fr.account.emailLabel, EMAIL);
    press(fr.account.login.submit);

    expect((await screen.findByRole("alert")).textContent).toBe(fr.account.login.invalid);
    const field = screen.getByRole("textbox", { name: fr.account.emailLabel });
    expect(field.getAttribute("aria-invalid")).toBe("true");
    expect(document.activeElement).toBe(field);
  });
});

// The checks made before sending are the API's (domain/moderation.py clean_email,
// domain/accounts.py): a refusal is then said on its field, not as a refusal of the API.
describe("the rules of an account, checked before sending", () => {
  it.each([
    "camille.temoin@example.org",
    "c+liste@sous.example.org",
    "C.Temoin@Example.ORG",
    "  c@example.org  ",
    "o'brien@example-test.org",
  ])("an address the API accepts: %s", (email) => {
    expect(isAccountEmail(email)).toBe(true);
  });

  it.each([
    ["a domain without a dot", "camille@localhost"],
    ["an empty label", "c@example..org"],
    ["a domain that starts with a dot", "c@.example.org"],
    ["a domain that ends with a dot", "c@example.org."],
    ["a character a domain cannot hold", "c@exa_mple.org"],
    ["a character a mail header would read", "c(d)@example.org"],
    ["an encoded word", "=?utf-8?q?x?=@example.org"],
    ["an accent", "camille@exémple.org"],
    ["two @", "a@b@example.org"],
    ["a space", "c d@example.org"],
    ["nothing before the @", "@example.org"],
    ["more than 254 characters", `${"c".repeat(243)}@example.org`],
  ])("an address the API refuses: %s", (_, email) => {
    expect(isAccountEmail(email)).toBe(false);
  });

  it.each([
    ["admin", true],
    [" Moderation ", true],
    ["paroles", true],
    ["deleted-user-0a1b2c3d4e5f", true],
    ["camille", false],
    ["administratrice", false],
    ["paroles-et-actes", false],
  ])("the handle %s is kept for the site: %s", (handle, reserved) => {
    expect(isReservedHandle(handle)).toBe(reserved);
  });
});

describe("LinkLanding", () => {
  function open(hash: string): void {
    window.history.replaceState(null, "", `/connexion/lien${hash}`);
    render(
      <StrictMode>
        <LinkLanding />
        <SessionProbe />
      </StrictMode>,
    );
  }

  // A mail scanner that opens the page, even running its scripts, signs nobody in: the token
  // is sent only when the button is pressed, and once.
  it("sends the token only when its button is pressed, once", async () => {
    const sent = stubFetch(() => json({ account: ACCOUNT }));
    open(`#${TOKEN}`);
    await act(async () => {});
    expect(sent).toEqual([]);

    const button = screen.getByRole("button", { name: fr.account.link.submit });
    fireEvent.click(button);
    fireEvent.click(button);

    await vi.waitFor(() => expect(push).toHaveBeenCalledWith("/compte"));
    expect(sent).toEqual([
      { url: "http://api.test/v1/auth/session", method: "POST", body: { token: TOKEN } },
    ]);
    // The token leaves the address: neither the history nor a copied address keeps it.
    expect(window.location.hash).toBe("");
    expect(screen.getByRole("status").textContent).toBe("signed-in");
  });

  // The page comes from the server, which does not know the address: the browser reads the
  // token when it takes the page over, not only when it draws the page itself.
  it("reads the token when the browser takes over the page the server sent", async () => {
    stubFetch(() => json({ account: ACCOUNT }));
    window.history.replaceState(null, "", `/connexion/lien#${TOKEN}`);
    const container = document.body.appendChild(document.createElement("div"));
    container.innerHTML = renderToString(<LinkLanding />);

    render(<LinkLanding />, { container, hydrate: true });

    expect(await screen.findByRole("button", { name: fr.account.link.submit })).toBeDefined();
  });

  it.each([
    [problem(410), fr.account.link.gone, fr.account.link.askAgain, "/connexion"],
    [problem(409), fr.account.link.taken, fr.account.link.signUpAgain, "/inscription"],
  ])("says why a link opens nothing, and where to go (%#)", async (answer, message, name, href) => {
    stubFetch(() => answer);
    open(`#${TOKEN}`);

    press(fr.account.link.submit);

    expect((await screen.findByRole("alert")).textContent).toBe(message);
    expect(screen.getByRole("link", { name }).getAttribute("href")).toBe(href);
    expect(window.location.hash).toBe("");
  });

  // A failure that may pass (no network, a server restarting) leaves the link usable: the same
  // button is there again, still holding the focus, under the message.
  it.each([
    ["no network", () => Promise.reject(new TypeError("fetch failed")), fr.account.errors.other],
    ["a server restarting", () => Promise.resolve(problem(503)), fr.account.errors.unavailable],
  ])("after %s, the link can be pressed again", async (_, failure, message) => {
    let calls = 0;
    const sent = stubFetch(() => (++calls === 1 ? failure() : json({ account: ACCOUNT })));
    open(`#${TOKEN}`);
    const button = screen.getByRole("button", { name: fr.account.link.submit });
    button.focus();

    fireEvent.click(button);

    expect((await screen.findByRole("alert")).textContent).toBe(message);
    const again = screen.getByRole("button", { name: fr.account.link.submit });
    expect(again).toBe(button);
    expect(document.activeElement).toBe(button);
    expect(window.location.hash).toBe(`#${TOKEN}`);

    fireEvent.click(again);

    await vi.waitFor(() => expect(push).toHaveBeenCalledWith("/compte"));
    expect(sent).toHaveLength(2);
  });

  // A token the API cannot read (cut by a mail program) will never open anything: the page
  // says the link is incomplete, not that an address or a handle should be checked.
  it("says a mangled link is incomplete, and offers a new one", async () => {
    stubFetch(() => problem(422));
    open(`#${TOKEN}`);

    press(fr.account.link.submit);

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe(fr.account.link.noToken);
    // The button is gone: the message takes the keyboard.
    expect(document.activeElement).toBe(alert);
    expect(screen.getByRole("link", { name: fr.account.link.askAgain }).getAttribute("href")).toBe(
      "/connexion",
    );
    expect(screen.queryByRole("button", { name: fr.account.link.submit })).toBeNull();
    expect(window.location.hash).toBe("");
  });

  it("without a token, sends nothing and offers a new link", () => {
    const sent = stubFetch(() => json({ account: ACCOUNT }));
    open("");

    expect(screen.getByText(fr.account.link.noToken)).toBeDefined();
    expect(screen.queryByRole("button", { name: fr.account.link.submit })).toBeNull();
    expect(screen.getByRole("link", { name: fr.account.link.askAgain }).getAttribute("href")).toBe(
      "/connexion",
    );
    expect(sent).toEqual([]);
  });
});

describe("AccountPanel", () => {
  // The page reads the account itself: the header learns it too, if it did not know yet.
  it("tells the header which account it shows", async () => {
    stubFetch(() => json(DETAILS));
    render(
      <>
        <AccountPanel />
        <SessionProbe />
      </>,
    );

    await screen.findByRole("definition", { name: fr.account.page.email });
    expect(screen.getByRole("status").textContent).toBe("signed-in");
  });

  it("shows the account, its address and the CGU it accepted", async () => {
    stubFetch(() => json(DETAILS));
    render(<AccountPanel />);

    const details = await screen.findByRole("definition", { name: fr.account.page.email });
    expect(details.textContent).toBe(EMAIL);
    expect(screen.getByRole("definition", { name: fr.account.page.handle }).textContent).toBe(
      `@${HANDLE}`,
    );
    expect(screen.getByRole("definition", { name: fr.account.page.createdAt }).textContent).toBe(
      "16 décembre 2026",
    );
    expect(screen.getByRole("definition", { name: fr.account.page.terms }).textContent).toBe(
      fr.account.page.termsVersion("16 décembre 2026"),
    );
  });

  it("without a session, offers to sign in", async () => {
    stubFetch(() => problem(401));
    render(<AccountPanel />);

    const signedOut = await screen.findByText(fr.account.page.signedOut);
    // It takes the place of the account, and the keyboard: a screen reader says it.
    expect(signedOut.getAttribute("role")).toBe("status");
    expect(document.activeElement).toBe(signedOut);
    expect(screen.getByRole("link", { name: fr.account.nav.signIn }).getAttribute("href")).toBe(
      "/connexion",
    );
  });

  // WebKit can fail a download whose blob address was let go at once: the address lives on a
  // minute, and the link is in the page when it is clicked.
  it("saves the export as a file, and lets its address go a minute later", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, toFake: ["setTimeout", "clearTimeout"] });
    const saved: string[] = [];
    vi.stubGlobal(
      "URL",
      class extends URL {
        static override createObjectURL = () => "blob:compte";
        static override revokeObjectURL = (url: string) => void saved.push(`revoked ${url}`);
      },
    );
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      saved.push(`${this.download} ${this.href}${this.isConnected ? "" : " (not in the page)"}`);
    });
    const sent = stubFetch((request) =>
      request.url.endsWith("/export")
        ? json({ format: "paroles.account-export/1" })
        : json(DETAILS),
    );
    render(<AccountPanel />);

    fireEvent.click(await screen.findByRole("button", { name: fr.account.page.export }));

    await vi.waitFor(() => expect(saved).toEqual(["compte-paroles.json blob:compte"]));
    expect(document.querySelector("a[download]")).toBeNull();
    vi.advanceTimersByTime(59_000);
    expect(saved).toHaveLength(1);
    vi.advanceTimersByTime(1_000);
    expect(saved).toEqual(["compte-paroles.json blob:compte", "revoked blob:compte"]);
    expect(sent.map((request) => `${request.method} ${request.url}`)).toEqual([
      "GET http://api.test/v1/account",
      "POST http://api.test/v1/account/export",
    ]);
    click.mockRestore();
    vi.useRealTimers();
  });

  it("signs out: the session ends, every reader knows, the reader goes home", async () => {
    const sent = stubFetch((request) =>
      request.url.endsWith("/logout") ? new Response(null, { status: 204 }) : json(DETAILS),
    );
    setSession(ACCOUNT);
    render(
      <>
        <AccountPanel />
        <SessionProbe />
      </>,
    );

    fireEvent.click(await screen.findByRole("button", { name: fr.account.page.logout }));

    await vi.waitFor(() => expect(push).toHaveBeenCalledWith("/"));
    expect(sent.at(-1)?.url).toBe("http://api.test/v1/auth/logout");
    expect(screen.getByRole("status").textContent).toBe("signed-out");
  });

  // The refusal is read with the field it is about, and stays with it.
  it("refuses a handle that is not the account's, on its own field", async () => {
    const sent = stubFetch(() => json(DETAILS));
    render(<AccountPanel />);
    const section = await screen.findByRole("region", { name: fr.account.page.deletion.title });
    const field = within(section).getByRole("textbox", {
      name: fr.account.page.deletion.confirmLabel,
    });
    expect(field.getAttribute("aria-invalid")).toBeNull();
    type(fr.account.page.deletion.confirmLabel, "autre-pseudo");

    fireEvent.click(within(section).getByRole("button", { name: fr.account.page.deletion.submit }));

    const error = within(section).getByRole("alert");
    expect(error.textContent).toBe(fr.account.page.errors.mismatch);
    expect(field.getAttribute("aria-invalid")).toBe("true");
    expect(field.getAttribute("aria-describedby")).toBe(error.id);
    expect(document.activeElement).toBe(field);
    expect(sent).toHaveLength(1);
  });

  // S25: the profile (/contributeur/HANDLE) is public by default; the contributor may hide it.
  it("hides the public profile when asked, and says so", async () => {
    const sent = stubFetch((request) =>
      request.url.endsWith("/profile") ? new Response(null, { status: 204 }) : json(DETAILS),
    );
    render(<AccountPanel />);
    const shown = await screen.findByRole("checkbox", { name: fr.account.page.profile.label });
    expect((shown as HTMLInputElement).checked).toBe(true);
    expect(
      screen.getByRole("link", { name: fr.account.page.profile.see }).getAttribute("href"),
    ).toBe(`/contributeur/${HANDLE}`);

    fireEvent.click(shown);

    expect(await screen.findByText(fr.account.page.profile.hidden)).toBeTruthy();
    expect((shown as HTMLInputElement).checked).toBe(false);
    expect(screen.queryByRole("link", { name: fr.account.page.profile.see })).toBeNull();
    expect(sent.at(-1)).toEqual({
      url: "http://api.test/v1/account/profile",
      method: "POST",
      body: { public_profile: false },
    });
  });

  it("shows a hidden profile again", async () => {
    const sent = stubFetch((request) =>
      request.url.endsWith("/profile")
        ? new Response(null, { status: 204 })
        : json({ ...DETAILS, public_profile: false }),
    );
    render(<AccountPanel />);
    const shown = await screen.findByRole("checkbox", { name: fr.account.page.profile.label });
    expect((shown as HTMLInputElement).checked).toBe(false);

    fireEvent.click(shown);

    expect(await screen.findByText(fr.account.page.profile.shown)).toBeTruthy();
    expect((shown as HTMLInputElement).checked).toBe(true);
    expect(sent.at(-1)?.body).toEqual({ public_profile: true });
  });

  it("keeps the profile as it was when the change fails, and says so", async () => {
    stubFetch((request) => (request.url.endsWith("/profile") ? problem(500) : json(DETAILS)));
    render(<AccountPanel />);
    const shown = await screen.findByRole("checkbox", { name: fr.account.page.profile.label });

    fireEvent.click(shown);

    expect(await screen.findByText(fr.account.page.errors.other)).toBeTruthy();
    expect((shown as HTMLInputElement).checked).toBe(true);
  });

  it("has no profile setting for a moderator's account, which contributes nothing", async () => {
    stubFetch(() => json({ ...DETAILS, roles: ["moderator"], public_profile: false }));
    render(<AccountPanel />);

    await screen.findByRole("definition", { name: fr.account.page.email });
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByText(fr.account.page.profile.title)).toBeNull();
  });

  it("deletes the account only once its handle is typed", async () => {
    const sent = stubFetch((request) =>
      request.url.endsWith("/deletion") ? new Response(null, { status: 204 }) : json(DETAILS),
    );
    setSession(ACCOUNT);
    render(<AccountPanel />);
    const remove = await screen.findByRole("button", { name: fr.account.page.deletion.submit });

    fireEvent.click(remove);
    expect(sent.map((request) => request.url)).toEqual(["http://api.test/v1/account"]);
    expect(remove.getAttribute("aria-disabled")).toBe("true");
    type(fr.account.page.deletion.confirmLabel, ` ${HANDLE.toUpperCase()} `);
    fireEvent.click(remove);

    const done = await screen.findByText(fr.account.page.deletion.done);
    expect(done.getAttribute("role")).toBe("status");
    expect(document.activeElement).toBe(done);
    expect(
      within(done.parentElement as HTMLElement)
        .getByRole("link")
        .getAttribute("href"),
    ).toBe("/");
    expect(sent.at(-1)).toEqual({
      url: "http://api.test/v1/account/deletion",
      method: "POST",
      body: { handle: HANDLE },
    });
  });
});
