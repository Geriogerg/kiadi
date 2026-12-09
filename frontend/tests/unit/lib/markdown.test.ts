import { describe, expect, it } from "vitest";
import { renderMarkdown } from "@/lib/markdown";

function page(source: string): HTMLElement {
  const container = document.createElement("div");
  container.innerHTML = renderMarkdown(source);
  return container;
}

describe("renderMarkdown", () => {
  it("renders headings, emphasis, lists and tables", () => {
    const html = page(
      "# Titre\n\nUn *mot* et du **gras**.\n\n- un\n- deux\n\n| a | b |\n|---|---|\n| 1 | 2 |\n",
    );

    expect(html.querySelector("h1")?.textContent).toBe("Titre");
    expect(html.querySelector("p em")?.textContent).toBe("mot");
    expect(html.querySelector("p strong")?.textContent).toBe("gras");
    expect([...html.querySelectorAll("ul li")].map((item) => item.textContent)).toEqual([
      "un",
      "deux",
    ]);
    expect(html.querySelector("table td")?.textContent).toBe("1");
  });

  it("gives a heading the anchor written after it", () => {
    const html = page("## Comment c’est *calculé* {#conclusion}\n\n## Sans ancre\n");

    const [anchored, plain] = [...html.querySelectorAll("h2")];
    expect(anchored?.id).toBe("conclusion");
    expect(anchored?.textContent).toBe("Comment c’est calculé");
    expect(plain?.hasAttribute("id")).toBe(false);
  });

  it("marks a link to another site, and leaves a link inside the site as it is", () => {
    const html = page(
      "[ailleurs](https://exemple.example/a?b=1&c=2) [formule](#conclusion) [chercher](/recherche)",
    );

    const [outside, anchor, inside] = [...html.querySelectorAll("a")];
    expect(outside?.getAttribute("href")).toBe("https://exemple.example/a?b=1&c=2");
    expect(outside?.getAttribute("rel")).toBe("noopener noreferrer external");
    expect([anchor?.getAttribute("href"), anchor?.hasAttribute("rel")]).toEqual([
      "#conclusion",
      false,
    ]);
    expect([inside?.getAttribute("href"), inside?.hasAttribute("rel")]).toEqual([
      "/recherche",
      false,
    ]);
  });

  it("never renders HTML, a script address or an image written in the source", () => {
    const html = page(
      [
        "<script>alert(1)</script>",
        'Du texte <b onclick="x()">en gras</b>.',
        "[piège](javascript:alert(1))",
        "![une image](https://exemple.example/i.png)",
      ].join("\n\n"),
    );

    expect(html.querySelector("script, b, img, [onclick]")).toBeNull();
    expect(html.querySelectorAll("a").length).toBe(0);
    expect(html.textContent).toContain("<script>alert(1)</script>");
    expect(html.textContent).toContain("piège");
    expect(html.textContent).toContain("une image");
  });
});
