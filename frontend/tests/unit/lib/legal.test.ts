import { afterEach, describe, expect, it, vi } from "vitest";
import { fr } from "@/i18n/fr";
import { LEGAL_PAGES, legalHtml, type LegalPage } from "@/lib/legal";

afterEach(() => vi.unstubAllEnvs());

// The real documents (docs/legal/pages/*.md), as the site shows them.
function page(name: LegalPage): HTMLElement {
  const container = document.createElement("div");
  container.innerHTML = legalHtml(name);
  return container;
}

const DURATION = /\d+\s+(jours?|mois|ans?|années?|heures?|semaines?)\b/i;
const DURATION_IN_WORDS =
  /\b(un|deux|trois|six|douze|trente)\s+(jours?|mois|ans?|années?|heures?|semaines?)\b/i;
const DRAFT = "Projet de texte, à relire par un juriste avant la mise en ligne";
const SITE_PAGES = [
  ...LEGAL_PAGES.map((name) => `/${name}`),
  "/methodologie",
  "/recherche",
  "/signaler",
  "/droit-de-reponse",
  "/inscription",
  "/connexion",
  "/compte",
  "/compte/contributions",
  "/contribuer",
  "/contribuer/regles",
  "/contribuer/personne",
  "/importer",
];

/** The elements of the section under the heading `#id`, up to the next one. */
function section(html: HTMLElement, id: string): Element[] {
  const nodes: Element[] = [];
  for (
    let node = html.querySelector(`#${id}`)?.nextElementSibling;
    node && node.tagName !== "H2";
  ) {
    nodes.push(node);
    node = node.nextElementSibling;
  }
  return nodes;
}

function textOf(nodes: Element[]): string {
  return nodes.map((node) => node.textContent ?? "").join(" ");
}

function linksOf(nodes: Element[]): string[] {
  return nodes.flatMap((node) =>
    [...node.querySelectorAll("a")].map((link) => link.getAttribute("href") ?? ""),
  );
}

describe("the legal documents", () => {
  it("are the four pages the footer links to", () => {
    expect([...LEGAL_PAGES]).toEqual(["mentions-legales", "confidentialite", "cgu", "contact-dsa"]);
  });

  it.each(LEGAL_PAGES)(
    "each legal document renders with one title and no raw HTML (%s)",
    (name) => {
      const html = page(name);
      const text = html.textContent ?? "";

      expect(html.querySelectorAll("h1").length).toBe(1);
      expect(html.querySelectorAll("h2").length).toBeGreaterThan(1);
      expect(text).not.toMatch(/\{#|\{\{|\}\}|<\/?[a-z]|\*\*|\]\(/);
      // A draft says so first, right under its title.
      expect(html.querySelector("h1 + blockquote")?.textContent).toContain(DRAFT);
      expect(text).not.toMatch(/ [:;?!%»]|« /);
    },
  );

  it.each(LEGAL_PAGES)(
    "%s links only to sections it holds, to pages of the site or to other sites",
    (name) => {
      const html = page(name);

      for (const link of html.querySelectorAll("a")) {
        const href = link.getAttribute("href") ?? "";
        if (href.startsWith("#")) {
          expect(html.querySelector(`[id="${href.slice(1)}"]`), href).not.toBeNull();
        } else if (href.startsWith("/")) {
          expect(SITE_PAGES, href).toContain(href.split("#")[0]);
        } else {
          expect(link.getAttribute("rel"), href).toBe("noopener noreferrer external");
        }
      }
    },
  );

  // Drafts: the durations are not validated (docs/legal/retention.md), and nobody is named.
  // The layout already holds `id="contenu"`, the target of its "Aller au contenu" link
  // (app/layout.tsx): a heading with the same anchor would make the page hold it twice.
  it.each(LEGAL_PAGES)("%s gives each anchor once, and none the layout already uses", (name) => {
    const ids = [...page(name).querySelectorAll("[id]")].map((element) => element.id);

    expect(new Set(ids).size).toBe(ids.length);
    expect(ids).not.toContain("contenu");
  });

  it.each(LEGAL_PAGES)("%s names nobody", (name) => {
    const text = page(name).textContent ?? "";

    expect(text).not.toContain("@");
    expect(text).not.toMatch(/https?:\/\//);
  });

  // The retention periods are given by one page only (docs/legal/retention.md): elsewhere, a
  // second copy could say something else. The window to contest a decision is no retention
  // period: the CGU give it in #recours and the contact page in #contester, nowhere else (S25c;
  // backend test_legal_terms.py keeps it equal to the code's).
  it.each([
    ["mentions-legales", null],
    ["cgu", "recours"],
    ["contact-dsa", "contester"],
  ] as const)(
    "%s gives no retention period, the window to contest only in its section",
    (name, window) => {
      const html = page(name);
      if (window !== null) {
        const nodes = section(html, window);
        const said = textOf(nodes);
        expect(
          said.match(new RegExp(DURATION_IN_WORDS, "gi"))?.map((d) => d.toLowerCase()),
        ).toEqual(expect.arrayContaining(["six mois"]));
        expect(said.replace(/\bsix mois\b/g, "")).not.toMatch(DURATION_IN_WORDS);
        expect(said).not.toMatch(DURATION);
        for (const node of nodes) node.remove();
      }
      const elsewhere = html.textContent ?? "";

      expect(elsewhere).not.toMatch(DURATION);
      expect(elsewhere).not.toMatch(DURATION_IN_WORDS);
    },
  );

  // S25c: a contributor contests on the site, a notifier by writing; each page leads to the other.
  it("the CGU and the contact page say how to contest a decision, and lead to each other", () => {
    const cgu = page("cgu");
    const contact = page("contact-dsa");

    expect(cgu.querySelector("#recours")?.tagName).toBe("H2");
    expect(contact.querySelector("#contester")?.tagName).toBe("H2");
    expect(linksOf(section(cgu, "recours"))).toContain("/contact-dsa#contester");
    expect(linksOf(section(cgu, "moderation"))).toContain("#recours");
    expect(linksOf(section(cgu, "contribuer"))).toContain("#recours");
    expect(linksOf(section(contact, "contester"))).toContain("/cgu#recours");
    expect(linksOf(section(contact, "suite"))).toContain("#contester");
    // The decision on a report is sent to whoever reported with an address (S25c).
    expect(textOf(section(contact, "suite"))).not.toContain("n’est pas envoyée automatiquement");
  });

  it("confidentialite gives the proposed periods of the register, in its section only", () => {
    const html = page("confidentialite");
    const heading = html.querySelector("#durees");
    const nodes = section(html, "durees");
    const periods = textOf(nodes);
    for (const node of nodes) node.remove();
    const elsewhere = html.textContent ?? "";

    expect(heading?.tagName).toBe("H2");
    expect(periods).toContain("proposées et en cours de validation");
    // docs/legal/retention.md: fingerprints, searches and feedback, closed reports.
    for (const period of ["30 jours", "12 mois", "3 ans"]) expect(periods).toContain(period);
    // docs/legal/retention.md: sign-in links, sessions, accounts (S19).
    for (const data of ["Lien de connexion", "Session", "Compte"]) expect(periods).toContain(data);
    expect(elsewhere).not.toMatch(DURATION);
    expect(elsewhere).not.toMatch(DURATION_IN_WORDS);
  });

  // The account forms link here (sign-up-form.tsx): what an account keeps, and its cookie.
  it("confidentialite says what an account keeps and what its cookie is for", () => {
    const html = page("confidentialite");
    const account = section(html, "compte");

    expect(html.querySelector("#compte")?.tagName).toBe("H2");
    expect(textOf(account)).toContain("cookie de session");
    expect(textOf(account)).toContain("chiffrée");
    expect(linksOf(account)).toContain("/compte");
    // The site has accounts and a cookie now: no section says otherwise.
    expect(html.textContent).not.toContain("Le site fonctionne sans compte");
    expect(html.querySelector("#sans-compte")?.textContent).not.toContain("sans cookie");
  });

  it("the CGU say how an account is created and deleted", () => {
    const account = section(page("cgu"), "compte");

    expect(page("cgu").querySelector("#compte")?.tagName).toBe("H2");
    expect(linksOf(account)).toEqual(
      expect.arrayContaining(["/inscription", "/compte", "/confidentialite#compte"]),
    );
    expect(textOf(account)).toContain("pseudonyme");
  });

  it("puts who publishes the site in place of the marks, and says what is missing", () => {
    const missing = page("mentions-legales").textContent ?? "";
    expect(missing.split(fr.legal.missing).length - 1).toBeGreaterThanOrEqual(4);

    vi.stubEnv("SITE_PUBLISHER", "Association Exemple");
    vi.stubEnv("SITE_PUBLICATION_DIRECTOR", "Personne D");
    vi.stubEnv("SITE_HOST", "Hébergeur Exemple, 1 rue de l’Exemple, 00000 Ville-Exemple");
    vi.stubEnv("SITE_CONTACT_EMAIL", "contact_dsa@example.org");
    const filled = page("mentions-legales").textContent ?? "";

    for (const value of [
      "Association Exemple",
      "Personne D",
      "Hébergeur Exemple, 1 rue de l’Exemple, 00000 Ville-Exemple",
      "contact_dsa@example.org",
    ]) {
      expect(filled).toContain(value);
    }
    expect(filled).not.toContain(fr.legal.missing);
  });

  it("shows a configured value as text, whatever it holds", () => {
    vi.stubEnv("SITE_PUBLISHER", "**Gras** <b>x</b> [lien](https://exemple.example) \n# Titre");
    const html = page("mentions-legales");

    expect(html.textContent).toContain("**Gras** <b>x</b> [lien](https://exemple.example) # Titre");
    expect(html.querySelectorAll("h1").length).toBe(1);
    expect(html.querySelector("b")).toBeNull();
    expect(html.querySelector("a[href^='https://exemple.example']")).toBeNull();
  });
});
