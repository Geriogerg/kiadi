import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PersonCombobox } from "@/components/person-combobox";
import { fr } from "@/i18n/fr";
import type { PersonCard } from "@/lib/paroles";
import { json, problem } from "../support/fixtures";
import { stubFetch } from "../support/fetch";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function person(letter: string, party: string | null = null): PersonCard {
  return {
    id: `22222222-2222-4222-8222-${letter.repeat(12)}`,
    display_name: `Personne ${letter.toUpperCase()}`,
    wikidata_qid: null,
    party:
      party === null
        ? null
        : { label: party, wikidata_qid: null, role: "member", start: null, end: null },
  };
}

const A = person("a", "Parti fictif");
const B = person("b");

function Field({ onChange = () => {} }: { onChange?: (person: PersonCard | null) => void }) {
  const [value, setValue] = useState<PersonCard | null>(null);
  return (
    <>
      <label htmlFor="person">{fr.search.personLabel}</label>
      <PersonCombobox
        inputId="person"
        value={value}
        delayMs={0}
        onChange={(chosen) => {
          setValue(chosen);
          onChange(chosen);
        }}
      />
    </>
  );
}

function input(): HTMLInputElement {
  return screen.getByRole("combobox", { name: fr.search.personLabel });
}

function type(text: string): void {
  fireEvent.change(input(), { target: { value: text } });
}

describe("PersonCombobox", () => {
  it("lists the persons whose name matches, with their party", async () => {
    const sent = stubFetch(() => json({ persons: [A, B] }));
    render(<Field />);

    type("pers");

    const options = await screen.findAllByRole("option");
    expect(options.map((option) => option.textContent)).toEqual([
      "Personne A — Parti fictif",
      "Personne B",
    ]);
    expect(sent.map((request) => request.url)).toEqual(["http://api.test/v1/persons?q=pers"]);
    expect(input().getAttribute("aria-expanded")).toBe("true");
    expect(input().getAttribute("aria-controls")).toBe(screen.getByRole("listbox").id);
    expect(screen.getByRole("status").textContent).toBe(fr.search.personCount(2));
  });

  it("asks nothing under two letters", async () => {
    const sent = stubFetch(() => json({ persons: [A] }));
    render(<Field />);

    type(" p ");
    await new Promise((resolve) => setTimeout(resolve, 20));

    expect(sent).toEqual([]);
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(input().getAttribute("aria-expanded")).toBe("false");
  });

  it("says when nobody matches, or when the search failed", async () => {
    let failing = false;
    stubFetch(() => (failing ? problem(500) : json({ persons: [] })));
    render(<Field />);

    type("zz");
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe(fr.search.personNone));
    failing = true;
    type("zzz");

    await waitFor(() => expect(screen.getByRole("status").textContent).toBe(fr.search.personError));
  });

  it("is usable from the keyboard", async () => {
    stubFetch(() => json({ persons: [A, B] }));
    const chosen: (PersonCard | null)[] = [];
    render(<Field onChange={(person) => chosen.push(person)} />);

    type("pers");
    const [first, second] = await screen.findAllByRole("option");
    expect(input().getAttribute("aria-activedescendant")).toBeNull();
    fireEvent.keyDown(input(), { key: "ArrowDown" });
    expect(input().getAttribute("aria-activedescendant")).toBe(first!.id);
    expect(first!.getAttribute("aria-selected")).toBe("true");
    fireEvent.keyDown(input(), { key: "ArrowDown" });
    fireEvent.keyDown(input(), { key: "ArrowDown" }); // wraps to the first
    fireEvent.keyDown(input(), { key: "ArrowUp" }); // and back to the last
    expect(input().getAttribute("aria-activedescendant")).toBe(second!.id);
    fireEvent.keyDown(input(), { key: "Enter" });

    expect(chosen.at(-1)).toEqual(B);
    expect(input().value).toBe("Personne B");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(input().getAttribute("aria-expanded")).toBe("false");
  });

  it("escape closes the list and keeps what was typed", async () => {
    stubFetch(() => json({ persons: [A] }));
    render(<Field />);

    type("pers");
    await screen.findAllByRole("option");
    fireEvent.keyDown(input(), { key: "Escape" });

    expect(screen.queryByRole("listbox")).toBeNull();
    expect(input().value).toBe("pers");
  });

  it("a click chooses a person, and typing again lets go of the choice", async () => {
    stubFetch(() => json({ persons: [A, B] }));
    const chosen: (PersonCard | null)[] = [];
    render(<Field onChange={(person) => chosen.push(person)} />);

    type("pers");
    fireEvent.click((await screen.findAllByRole("option"))[0]!);
    expect(input().value).toBe("Personne A");
    type("Personne");

    expect(chosen).toEqual([A, null]);
  });

  it("a late answer does not replace a newer one", async () => {
    const answers: ((response: Response) => void)[] = [];
    const sent = stubFetch(() => new Promise<Response>((resolve) => answers.push(resolve)));
    render(<Field />);

    type("pe");
    await waitFor(() => expect(sent).toHaveLength(1));
    type("per");
    await waitFor(() => expect(sent).toHaveLength(2));
    answers[1]!(json({ persons: [B] }));
    await screen.findByRole("option", { name: "Personne B" });
    answers[0]!(json({ persons: [A] }));
    await new Promise((resolve) => setTimeout(resolve, 20));

    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      "Personne B",
    ]);
  });
});
