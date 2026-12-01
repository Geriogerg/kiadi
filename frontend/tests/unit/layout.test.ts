import { describe, expect, it } from "vitest";
import { metadata } from "@/app/layout";

describe("root metadata", () => {
  it("keeps every page out of search engines by default", () => {
    expect(metadata.robots).toEqual({ index: false, follow: false });
  });
});
