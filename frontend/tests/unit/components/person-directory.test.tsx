import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { PersonDirectory } from "@/components/person-directory";
import { fr } from "@/i18n/fr";
import { covered, onPage, PERSON_ID, QUERY_ID } from "../support/fixtures";

afterEach(cleanup);

describe("PersonDirectory", () => {
  it("gives each person's name, party and number of statements, and leads to their profile", () => {
    render(
      <PersonDirectory
        persons={[
          covered(PERSON_ID, "Personne A", 2420, "Parti fictif"),
          covered(QUERY_ID, "Personne B", 1),
        ]}
      />,
    );

    const [first, second] = screen.getAllByRole("listitem") as [HTMLElement, HTMLElement];
    expect(within(first).getByRole("link", { name: "Personne A" }).getAttribute("href")).toBe(
      `/personne/${PERSON_ID}`,
    );
    expect(onPage(first.textContent ?? "")).toBe(
      onPage(`Personne AParti fictif${fr.separator}2 420 prises de parole`),
    );
    expect(onPage(second.textContent ?? "")).toBe("Personne B1 prise de parole");
  });
});
