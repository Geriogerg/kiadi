import { describe, expect, it } from "vitest";
import { contributionRulesHtml } from "@/lib/contribution-rules";

// The real document (docs/contribuer.md), as the site shows it at /contribuer/regles.
function rules(): HTMLElement {
  const container = document.createElement("div");
  container.innerHTML = contributionRulesHtml();
  return container;
}

// The pages a link of the rules may lead to.
const SITE_PAGES = ["/cgu", "/contribuer", "/contribuer/personne", "/compte/contributions"];

describe("the rules of the contributions", () => {
  it("render with one title, their sections, and no raw markdown", () => {
    const html = rules();
    const text = html.textContent ?? "";

    expect(html.querySelectorAll("h1").length).toBe(1);
    expect([...html.querySelectorAll("h2")].map((heading) => heading.id)).toEqual([
      "proposer",
      "etapes",
      "verification",
      "limites",
      "publie",
    ]);
    expect(text).not.toMatch(/\{#|\*\*|\]\(/);
    // French typography: a non-breaking space before « : ; ? ! » and inside the quotes.
    expect(text).not.toMatch(/ [:;?!%»]|« /);
  });

  it("link only to pages of the site", () => {
    for (const link of rules().querySelectorAll("a")) {
      const href = link.getAttribute("href") ?? "";
      expect(SITE_PAGES, href).toContain(href.split("#")[0]);
    }
  });

  it("say the limits a proposal is checked against", () => {
    const text = rules().textContent ?? "";

    expect(text).toMatch(/3\s000 caractères/);
    expect(text).toContain("x.com");
    expect(text).toMatch(/personne\s+privée\s+ne\s+sont\s+jamais\s+acceptés/);
  });
});
