import { describe, expect, it } from "vitest";
import { around } from "@/lib/context";
import { passageId, statement } from "../support/fixtures";

describe("around", () => {
  it("a passage inside a statement has its neighbours of the same statement around it", () => {
    expect(around(statement(), passageId(2))).toEqual({
      before: [{ speaker: "Personne A", text: "Premier passage." }],
      after: [{ speaker: "Personne A", text: "Troisième passage." }],
    });
  });

  it("the first passage of a statement comes after what the others said before", () => {
    expect(around(statement(), passageId(1))).toEqual({
      before: [
        { speaker: "Personne B", text: "Question posée avant." },
        { speaker: "Personne C", text: "Remarque juste avant." },
      ],
      after: [{ speaker: "Personne A", text: "Deuxième passage." }],
    });
  });

  it("the last passage of a statement comes before what the others said after", () => {
    expect(around(statement(), passageId(3)).after).toEqual([
      { speaker: "Personne B", text: "Réponse donnée après." },
    ]);
  });

  it("a passage the statement no longer holds gets the context of the whole statement", () => {
    const found = around(statement(), passageId(42));

    expect(found.before.map((item) => item.speaker)).toEqual(["Personne B", "Personne C"]);
    expect(found.after.map((item) => item.speaker)).toEqual(["Personne B"]);
  });

  it("orders the passages of the statement by their ordinal", () => {
    const shuffled = statement();
    shuffled.passages.reverse();

    expect(around(shuffled, passageId(2)).before).toEqual([
      { speaker: "Personne A", text: "Premier passage." },
    ]);
  });
});
