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

  it("changes for every reader at once", () => {
    const first = renderHook(() => useSession());
    const second = renderHook(() => useSession());

    act(() => setSession(ACCOUNT));
    expect(first.result.current).toEqual({ status: "signed-in", account: ACCOUNT });
    act(() => setSession(null));

    expect(second.result.current).toEqual({ status: "signed-out" });
  });
});
