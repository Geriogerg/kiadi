import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import HomePage from "@/app/page";
import { fr } from "@/i18n/fr";

afterEach(cleanup);

describe("HomePage", () => {
  it("shows the app name, the tagline and links to the search and to the methodology", () => {
    render(<HomePage />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(fr.app.name);
    expect(screen.getByText(fr.app.tagline)).toBeDefined();
    expect(screen.getByRole("link", { name: fr.home.methodologyLink }).getAttribute("href")).toBe(
      "/methodologie",
    );
    expect(screen.getByRole("link", { name: fr.home.searchLink }).getAttribute("href")).toBe(
      "/recherche",
    );
  });
});
