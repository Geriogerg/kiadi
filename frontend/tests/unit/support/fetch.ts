import { vi } from "vitest";

export interface Sent {
  url: string;
  method: string;
  body: unknown;
  /** The body as it was given to fetch, when it is not text (a file sent as its bytes). */
  raw?: unknown;
  contentType?: string | null;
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
      if (init?.body !== undefined && init.body !== null && typeof init.body !== "string") {
        request.raw = init.body;
        request.contentType = new Headers(init.headers).get("content-type");
      }
      sent.push(request);
      if (init?.signal?.aborted) throw new DOMException("aborted", "AbortError");
      return answer(request);
    }),
  );
  return sent;
}
