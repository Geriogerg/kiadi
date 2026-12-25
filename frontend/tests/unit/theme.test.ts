import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// The colours of the site (roadmap S36), read from its style sheet: every pair a page may show
// keeps the contrast WCAG 2.2 asks for (AA), in light and in dark.
const APP = join(__dirname, "../../src/app");
const CSS = readFileSync(join(APP, "globals.css"), "utf8");

type Theme = Record<string, string>;

function theme(block: string | undefined): Theme {
  const colours = (block ?? "").matchAll(/--([a-z-]+):\s*(#[0-9a-f]{6});/g);
  return Object.fromEntries([...colours].map(([, name, value]) => [name, value]));
}

const [light, dark] = [...CSS.matchAll(/:root\s*\{([^}]*)\}/g)].map((found) => theme(found[1]));

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((at) => {
    const value = parseInt(hex.slice(at, at + 2), 16) / 255;
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(one: string, other: string): number {
  const [low, high] = [luminance(one), luminance(other)].sort((a, b) => a - b) as [number, number];
  return (high + 0.05) / (low + 0.05);
}

const BACKGROUNDS = ["background", "surface", "card"];
const TEXTS = ["foreground", "muted", "accent", "for", "against"];
const TEXT_PAIRS: [string, string][] = [
  ...TEXTS.flatMap((text) => BACKGROUNDS.map((under): [string, string] => [text, under])),
  ["accent-foreground", "accent"],
  ["mark-foreground", "mark"],
  ["diff-foreground", "inserted"],
  ["diff-foreground", "deleted"],
];

describe.each([
  ["light", light],
  ["dark", dark],
])("the colours of the site, %s", (_, colours) => {
  it.each(TEXT_PAIRS)("%s on %s is readable (4.5:1)", (text, under) => {
    expect(colours?.[text], text).toBeDefined();
    expect(colours?.[under], under).toBeDefined();
    expect(contrast(colours![text]!, colours![under]!)).toBeGreaterThanOrEqual(4.5);
  });

  it.each(BACKGROUNDS)("the border of a control shows on %s (3:1)", (under) => {
    expect(contrast(colours![under]!, colours!.control!)).toBeGreaterThanOrEqual(3);
  });
});

describe("the font of the site", () => {
  it("is a file of the site, with its licence beside it", () => {
    expect(existsSync(join(APP, "fonts/newsreader-latin.woff2"))).toBe(true);
    expect(readFileSync(join(APP, "fonts/OFL.txt"), "utf8")).toContain(
      "SIL OPEN FONT LICENSE Version 1.1",
    );
  });

  it("writes the titles and the words of a person", () => {
    expect(CSS).toMatch(/h1,\s*h2,\s*h3,\s*blockquote\s*\{[^}]*var\(--font-serif\)/);
  });
});
