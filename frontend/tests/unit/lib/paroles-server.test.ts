// @vitest-environment node
import { afterEach, describe, expect, it, vi } from "vitest";
import { getPerson } from "@/lib/paroles";
import { json, PERSON, PERSON_ID } from "../support/fixtures";
import { stubFetch } from "../support/fetch";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

// On the server (no `window`), a page is rendered from the API as the server reaches it: in a
// container network, that is not the address the browser uses.
describe("the API calls of the server", () => {
  it("go to the internal address of the API", async () => {
    vi.stubEnv("API_INTERNAL_URL", "http://api.internal:8000/");
    const sent = stubFetch(() => json(PERSON));

    await getPerson(PERSON_ID);

    expect(sent.map((request) => request.url)).toEqual([
      `http://api.internal:8000/v1/persons/${PERSON_ID}`,
    ]);
  });

  it("go to the public address when no internal one is set", async () => {
    const sent = stubFetch(() => json(PERSON));

    await getPerson(PERSON_ID);

    expect(sent.map((request) => request.url)).toEqual([`http://api.test/v1/persons/${PERSON_ID}`]);
  });
});
