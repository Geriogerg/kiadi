import { describe, expect, it } from "vitest";
import { fr } from "@/i18n/fr";
import { methodologyHtml } from "@/lib/methodology";

// The real document (docs/methodology.md), as the site shows it.
function page(): HTMLElement {
  const container = document.createElement("div");
  container.innerHTML = methodologyHtml();
  return container;
}

describe("the methodology document", () => {
  it("has one title and the section the conclusion of a search links to", () => {
    const html = page();

    expect(html.querySelectorAll("h1").length).toBe(1);
    expect(html.querySelector("#conclusion")?.tagName).toBe("H2");
    expect(html.querySelectorAll("h2").length).toBeGreaterThan(3);
  });

  // The list of themes of a profile links here ("Comment les thèmes sont attribués").
  it("has the section about themes that a profile links to", () => {
    const section = page().querySelector("#themes");

    expect(section?.tagName).toBe("H2");
    expect(section?.textContent).toContain("thèmes");
  });

  // The accounts on X of a profile link here ("Comment les tweets sont vérifiés").
  it("has the section about tweets that a profile links to", () => {
    const section = page().querySelector("#tweets");

    expect(section?.tagName).toBe("H2");
    expect(section?.nextElementSibling?.textContent).toContain("x.com");
  });

  // S37-a71: every level a statement shown to a reader may carry is explained, by the label the
  // site gives it; « pending » and « rejected » are never public.
  it("names every verification level a reader can see, as the site labels it", () => {
    const section = page().querySelector("#verification");
    let explained = "";
    for (let next = section?.nextElementSibling; next && next.tagName !== "H2";) {
      explained += next.textContent ?? "";
      next = next.nextElementSibling;
    }
    const { verification } = fr.passage;
    const shown = [
      verification.official,
      verification.auto_verified,
      verification.quote_found_unrated_source,
      verification.human_verified,
      verification.sample_checked,
      verification.unverifiable,
    ];

    for (const label of shown) expect(explained, label).toContain(label);
  });

  it("links only to sections it holds, to pages of the site or to other sites", () => {
    const html = page();
    const pages = [
      "/recherche",
      "/signaler",
      "/droit-de-reponse",
      "/confidentialite",
      "/cgu",
      "/contact-dsa",
    ];

    for (const link of html.querySelectorAll("a")) {
      const href = link.getAttribute("href") ?? "";
      if (href.startsWith("#")) {
        expect(html.querySelector(`[id="${href.slice(1)}"]`), href).not.toBeNull();
      } else if (href.startsWith("/")) {
        expect(pages, href).toContain(href.split("#")[0]);
      } else {
        expect(link.getAttribute("rel"), href).toBe("noopener noreferrer external");
      }
    }
  });

  // The retention periods are given by one page only, /confidentialite (docs/legal/retention.md).
  it("gives no retention period and sends to the page that gives them", () => {
    const html = page();
    const text = html.textContent ?? "";

    expect(text).not.toMatch(/\d+\s+(jours?|mois|ans?|années?)\b/i);
    expect(text).not.toMatch(/\b(un|deux|trois|six|douze|trente)\s+(jours?|mois|ans?|années?)\b/i);
    const data = html.querySelector("#donnees")?.nextElementSibling;
    expect(data?.querySelector("a[href='/confidentialite#durees']")).not.toBeNull();
  });

  // Accounts exist since S19: the document no longer says the site has none.
  it("says what an account is for and where its data is told", () => {
    const data = page().querySelector("#donnees")?.nextElementSibling;

    expect(data?.textContent).not.toContain("Le site fonctionne sans compte");
    expect(data?.querySelector("a[href='/confidentialite#compte']")).not.toBeNull();
  });

  // The report and reply forms exist since S15: the document sends to them as they are.
  it("no longer says that a form is not online", () => {
    const section = page().querySelector("#erreurs")?.nextElementSibling;

    expect(
      section?.querySelectorAll("a[href='/signaler'], a[href='/droit-de-reponse']"),
    ).toHaveLength(2);
    expect(section?.textContent).not.toContain("pas encore en ligne");
  });

  it("leaves no markup unrendered", () => {
    const text = page().textContent ?? "";

    expect(text).not.toMatch(/\{#|<\/?[a-z]|\*\*|\]\(/);
  });

  it("never breaks a line before French punctuation", () => {
    const text = page().textContent ?? "";

    expect(text).toContain("«\u00a0pour\u00a0»");
    expect(text).not.toMatch(/ [:;?!%»]|« /);
  });
});
