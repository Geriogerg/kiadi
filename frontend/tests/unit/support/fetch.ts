import { vi } from "vitest";

export interface Sent {
  url: string;
  method: string;
  body: unknown;
}

/**
 * Replace `fetch` by `answer`. Returns the requests made, in order. Restore with
 * `vi.unstubAllGlobals()`.
 */
export function stubFetch(answer: (request: Sent) => Response | Promise<Response>): Sent[] {
  const sent: Sent[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof fetch>(async (input, init) => {
      const request: Sent = {
        url: String(input),
        method: init?.method ?? "GET",
        body: typeof init?.body === "string" ? JSON.parse(init.body) : null,
      };
      sent.push(request);
      if (init?.signal?.aborted) throw new DOMException("aborted", "AbortError");
      return answer(request);
    }),
  );
  return sent;
}
