import { cleanup, render, screen, within } from "@testing-library/react";
import { createElement, isValidElement, type ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import RootLayout, { metadata } from "@/app/layout";
import { AccountNav, ContributeNav } from "@/components/account-nav";
import { MethodBanner } from "@/components/method-banner";
import { SiteFooter } from "@/components/site-footer";
import { fr } from "@/i18n/fr";

// Next replaces the call when it builds the site; nothing does in a unit test.
vi.mock("next/font/local", () => ({ default: () => ({ variable: "font-of-the-site" }) }));

afterEach(cleanup);

/** Whether a tree of elements, not rendered, holds an element of this component. */
function holds(node: ReactNode, component: unknown): boolean {
  if (Array.isArray(node)) return node.some((child) => holds(child, component));
  if (!isValidElement<{ children?: ReactNode }>(node)) return false;
  return node.type === component || holds(node.props.children, component);
}

/** The addresses of the links of a tree of elements, not rendered. */
function hrefs(node: ReactNode): string[] {
  if (Array.isArray(node)) return node.flatMap(hrefs);
  if (!isValidElement<{ children?: ReactNode; href?: unknown }>(node)) return [];
  const own = typeof node.props.href === "string" ? [node.props.href] : [];
  return [...own, ...hrefs(node.props.children)];
}

describe("root metadata", () => {
  it("keeps every page out of search engines by default", () => {
    expect(metadata.robots).toEqual({ index: false, follow: false });
  });
});

describe("the site footer", () => {
  it("the footer links to the legal pages and to the report contact", () => {
    render(createElement(SiteFooter));

    const footer = screen.getByRole("contentinfo");
    const links = within(within(footer).getByRole("navigation", { name: fr.footer.label }))
      .getAllByRole("link")
      .map((link) => [link.textContent, link.getAttribute("href")]);
    expect(links).toEqual([
      [fr.footer.methodology, "/methodologie"],
      [fr.legal.titles["mentions-legales"], "/mentions-legales"],
      [fr.legal.titles.confidentialite, "/confidentialite"],
      [fr.legal.titles.cgu, "/cgu"],
      [fr.legal.titles["contact-dsa"], "/contact-dsa"],
    ]);
  });

  it("is on every page: the layout holds it, after the content", () => {
    const page = RootLayout({ children: null });

    expect(holds(page, SiteFooter)).toBe(true);
  });
});

describe("the site header", () => {
  // Signing in, or reaching one's account, from every page.
  it("holds the link to the account", () => {
    const page = RootLayout({ children: null });

    expect(holds(page, AccountNav)).toBe(true);
  });

  // S24: proposing a statement, from every page (S25: but a moderator's, ContributeNav).
  it("links to the contribution page", () => {
    const page = RootLayout({ children: null });

    expect(holds(page, ContributeNav)).toBe(true);
    expect(hrefs(page)).not.toContain("/contribuer");
  });

  // S36: the search is the home page, behind the name of the site; the directory has its link.
  it("links to the home page, the persons and the methodology", () => {
    const page = RootLayout({ children: null });

    expect(hrefs(page).filter((href) => href.startsWith("/"))).toEqual([
      "/",
      "/personnes",
      "/methodologie",
    ]);
  });

  // Roadmap S12: how to read what the site shows, on every page.
  it("is followed by the notice on the method", () => {
    expect(holds(RootLayout({ children: null }), MethodBanner)).toBe(true);
  });

  it("is written with the font of the site", () => {
    const page = RootLayout({ children: null });

    expect(isValidElement<{ className: string }>(page) && page.props.className).toContain(
      "font-of-the-site",
    );
  });
});
