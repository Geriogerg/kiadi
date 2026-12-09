import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { TimelineFilters } from "@/components/timeline-filters";
import { fr } from "@/i18n/fr";
import { NO_FILTERS } from "@/lib/profile";
import { PERSON_ID } from "../support/fixtures";

afterEach(cleanup);

describe("TimelineFilters", () => {
  it("is a plain form that writes the period into the address", () => {
    const { container } = render(
      <TimelineFilters
        personId={PERSON_ID}
        filters={{ ...NO_FILTERS, from: "2026-01-01", to: "2026-03-10" }}
      />,
    );

    const form = container.querySelector("form")!;
    // Sent by the browser itself: the page works without JavaScript.
    expect(form.getAttribute("method")).toBe("get");
    expect(form.getAttribute("action")).toBe(`/personne/${PERSON_ID}`);
    const from = screen.getByLabelText(fr.profile.filters.from) as HTMLInputElement;
    const to = screen.getByLabelText(fr.profile.filters.to) as HTMLInputElement;
    expect([from.type, from.name, from.value]).toEqual(["date", "du", "2026-01-01"]);
    expect([to.type, to.name, to.value]).toEqual(["date", "au", "2026-03-10"]);
    expect(screen.getByRole("group", { name: fr.profile.filters.title })).toBeDefined();
    expect(screen.getByRole("button", { name: fr.profile.filters.submit })).toBeDefined();
  });

  it("keeps the chosen theme and starts again from the first page", () => {
    const { container } = render(
      <TimelineFilters
        personId={PERSON_ID}
        filters={{ ...NO_FILTERS, theme: "retraites", cursor: "abc" }}
      />,
    );

    const hidden = [...container.querySelectorAll("input[type=hidden]")] as HTMLInputElement[];
    expect(hidden.map((input) => [input.name, input.value])).toEqual([["theme", "retraites"]]);
  });

  it("offers to clear the filters only when there are some", () => {
    const { rerender } = render(
      <TimelineFilters personId={PERSON_ID} filters={{ ...NO_FILTERS, cursor: "abc" }} />,
    );

    expect(screen.queryByRole("link", { name: fr.profile.filters.reset })).toBeNull();

    rerender(
      <TimelineFilters personId={PERSON_ID} filters={{ ...NO_FILTERS, from: "2026-01-01" }} />,
    );
    expect(screen.getByRole("link", { name: fr.profile.filters.reset }).getAttribute("href")).toBe(
      `/personne/${PERSON_ID}`,
    );
  });
});
