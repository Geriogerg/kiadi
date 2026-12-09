// The evidence of a stance label inside its passage (roadmap S12).

export interface Span {
  start: number;
  end: number;
}

export interface CutText {
  before: string;
  evidence: string;
  after: string;
}

/**
 * The passage cut around its evidence. The API gives positions in characters as Python counts
 * them (code points); a JavaScript string counts UTF-16 units, so the text is cut by code points.
 * A span that does not fit the text highlights nothing: the passage is always shown whole.
 */
export function cutEvidence(text: string, span: Span | null): CutText {
  const whole = { before: text, evidence: "", after: "" };
  if (span === null) return whole;
  const points = Array.from(text);
  const { start, end } = span;
  if (!Number.isInteger(start) || !Number.isInteger(end)) return whole;
  if (start < 0 || end <= start || end > points.length) return whole;
  return {
    before: points.slice(0, start).join(""),
    evidence: points.slice(start, end).join(""),
    after: points.slice(end).join(""),
  };
}
