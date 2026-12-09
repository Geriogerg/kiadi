// What was said just before and just after a passage, in its source (roadmap S12).
import type { Statement } from "@/lib/paroles";

export interface Turn {
  speaker: string;
  text: string;
}

export interface Around {
  before: Turn[];
  after: Turn[];
}

/**
 * The words around one passage of a statement: its neighbours inside the statement, by the same
 * person; at the edges of the statement, what the API gives as said before and after it. A
 * passage the statement no longer holds (cut again since) gets the context of the statement.
 */
export function around(statement: Statement, passageId: string): Around {
  const passages = [...statement.passages].sort((a, b) => a.ordinal - b.ordinal);
  const index = passages.findIndex((item) => item.id === passageId);
  const own = (text: string): Turn => ({ speaker: statement.person.display_name, text });
  const others = (items: Statement["context"]["before"]): Turn[] =>
    items.map((item) => ({ speaker: item.person.display_name, text: item.text }));
  const previous = index > 0 ? passages[index - 1] : undefined;
  const next = index >= 0 ? passages[index + 1] : undefined;
  return {
    before: previous ? [own(previous.text)] : others(statement.context.before),
    after: next ? [own(next.text)] : others(statement.context.after),
  };
}
