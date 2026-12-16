import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { forgetSession, refreshSession, setSession, useSession } from "@/lib/session";
import { json, problem } from "../support/fixtures";

const ACCOUNT = { handle: "camille-temoin", roles: [] };

afterEach(() => {
  vi.unstubAllGlobals();
  forgetSession();
});

// S19: every page's header shows who is signed in; signing in, out or deleting the account
// changes it at once, without reloading the page.
describe("the session of the browser", () => {
  it("is unknown until it is asked for, then names the account", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async () => json({ account: ACCOUNT })),
    );
    const { result } = renderHook(() => useSession());

    expect(result.current).toEqual({ status: "unknown" });
    await act(() => refreshSession());

    expect(result.current).toEqual({ status: "signed-in", account: ACCOUNT });
  });

  it("names nobody when the API says so, or cannot be reached", async () => {
    const answers = [json({ account: null }), problem(503)];
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async () => answers.shift() ?? problem(500)),
    );
    const { result } = renderHook(() => useSession());

    await act(() => refreshSession());
    expect(result.current).toEqual({ status: "signed-out" });
    act(() => setSession(ACCOUNT));
    await act(() => refreshSession());
    expect(result.current).toEqual({ status: "signed-out" });
  });

  // A sign-in, a sign-out or a deletion in another tab, or a failure that passed: the header is
  // right again when the reader comes back to the page.
  it("asks again when the page comes back into view", async () => {
    const answers = [json({ account: ACCOUNT }), json({ account: null })];
    const mock = vi.fn<typeof fetch>(async () => answers.shift() ?? problem(500));
    vi.stubGlobal("fetch", mock);
    const { result, unmount } = renderHook(() => useSession());
    await act(() => refreshSession());
    expect(result.current).toEqual({ status: "signed-in", account: ACCOUNT });
    const visibility = vi.spyOn(document, "visibilityState", "get");

    visibility.mockReturnValue("hidden");
    act(() => void document.dispatchEvent(new Event("visibilitychange")));
    expect(mock).toHaveBeenCalledTimes(1);
    visibility.mockReturnValue("visible");
    act(() => void document.dispatchEvent(new Event("visibilitychange")));

    await vi.waitFor(() => expect(result.current).toEqual({ status: "signed-out" }));
    expect(mock).toHaveBeenCalledTimes(2);
    unmount();
    visibility.mockRestore();
  });

  // Signing out while the API is still answering who is signed in: the answer, older than the
  // sign-out, does not bring the account back.
  it("drops an answer older than a change made since it was asked", async () => {
    let answer: (response: Response) => void = () => {};
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(() => new Promise<Response>((resolve) => (answer = resolve))),
    );
    const { result, unmount } = renderHook(() => useSession());

    const asked = refreshSession();
    act(() => setSession(null));
    answer(json({ account: ACCOUNT }));
    await act(() => asked);

    expect(result.current).toEqual({ status: "signed-out" });
    unmount();
  });

  it("changes for every reader at once", () => {
    const first = renderHook(() => useSession());
    const second = renderHook(() => useSession());

    act(() => setSession(ACCOUNT));
    expect(first.result.current).toEqual({ status: "signed-in", account: ACCOUNT });
    act(() => setSession(null));

    expect(second.result.current).toEqual({ status: "signed-out" });
  });
});
