import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { TopicList } from "@/components/topic-list";
import { fr } from "@/i18n/fr";
import { NO_FILTERS } from "@/lib/profile";
import { onPage, PERSON_ID, TOPICS } from "../support/fixtures";

afterEach(cleanup);

const PERIOD = { ...NO_FILTERS, from: "2026-01-01", cursor: "abc" };

describe("TopicList", () => {
  it("lists each theme with how many passages carry it", () => {
    render(<TopicList personId={PERSON_ID} topics={TOPICS} filters={NO_FILTERS} />);

    const region = screen.getByRole("region", { name: fr.profile.topics.title });
    const items = within(region).getAllByRole("listitem");
    expect(items.map((item) => item.textContent)).toEqual([
      onPage(`Retraites ${fr.profile.topics.count(12)}`),
      onPage(`Santé ${fr.profile.topics.count(1)}`),
    ]);
    expect(fr.profile.topics.count(1)).toContain("1 passage");
    // Automatic labels: the page says so, and where the method is explained.
    expect(within(region).getByText(fr.profile.topics.automatic)).toBeDefined();
    expect(
      within(region).getByRole("link", { name: fr.profile.topics.method }).getAttribute("href"),
    ).toBe("/methodologie#themes");
  });

  it("makes each theme a link that filters the timeline, from its first page", () => {
    render(<TopicList personId={PERSON_ID} topics={TOPICS} filters={PERIOD} />);

    expect(screen.getByRole("link", { name: /Retraites/ }).getAttribute("href")).toBe(
      `/personne/${PERSON_ID}?theme=retraites&du=2026-01-01`,
    );
    expect(screen.queryByText(fr.profile.topics.all)).toBeNull();
  });

  it("marks the chosen theme, defines it and offers to leave it", () => {
    render(
      <TopicList
        personId={PERSON_ID}
        topics={TOPICS}
        filters={{ ...PERIOD, theme: "retraites" }}
      />,
    );

    expect(screen.getByRole("link", { name: /Retraites/ }).getAttribute("aria-current")).toBe(
      "true",
    );
    expect(screen.getByRole("link", { name: /Santé/ }).getAttribute("aria-current")).toBeNull();
    expect(
      screen.getByText(onPage(fr.profile.topics.definition("Retraites", TOPICS[0]!.definition!))),
    ).toBeDefined();
    expect(screen.getByRole("link", { name: fr.profile.topics.all }).getAttribute("href")).toBe(
      `/personne/${PERSON_ID}?du=2026-01-01`,
    );
  });

  it("says so when no theme was given yet", () => {
    render(<TopicList personId={PERSON_ID} topics={[]} filters={NO_FILTERS} />);

    expect(screen.getByText(fr.profile.topics.none)).toBeDefined();
    expect(screen.queryByRole("list")).toBeNull();
  });
});
