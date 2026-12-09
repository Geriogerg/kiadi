// Our public documents (docs/methodology.md, docs/legal/pages) as HTML, rendered on the server
// when the site is built (roadmap S13, ADR-0024). A document is ours, yet nothing it holds is trusted as
// HTML: raw HTML is shown as text, an image as its description, and a link is kept only when it
// stays inside the site or goes to an http(s) address.
import { Marked, type Tokens } from "marked";

const ANCHOR = /\s*\{#([a-z][a-z0-9-]*)\}\s*$/;
const INSIDE = /^[/#](?!\/)/;
const OUTSIDE = /^https?:\/\//i;

function escapeHtml(text: string): string {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

const marked = new Marked({ async: false, gfm: true }).use({
  renderer: {
    // `## Title {#anchor}` gives the heading the id that other pages link to.
    heading({ tokens, depth, text }: Tokens.Heading): string {
      const anchor = ANCHOR.exec(text)?.[1];
      const inner = this.parser.parseInline(tokens).replace(ANCHOR, "");
      const id = anchor === undefined ? "" : ` id="${anchor}"`;
      return `<h${depth}${id}>${inner}</h${depth}>\n`;
    },
    html({ text }: Tokens.HTML | Tokens.Tag): string {
      return escapeHtml(text);
    },
    link({ href, tokens }: Tokens.Link): string {
      const inner = this.parser.parseInline(tokens);
      if (INSIDE.test(href)) return `<a href="${escapeHtml(href)}">${inner}</a>`;
      if (OUTSIDE.test(href)) {
        return `<a href="${escapeHtml(href)}" rel="noopener noreferrer external">${inner}</a>`;
      }
      return inner;
    },
    image({ text }: Tokens.Image): string {
      return escapeHtml(text);
    },
  },
});

/** The HTML of a Markdown document. Server side only: the renderer is not sent to browsers. */
export function renderMarkdown(source: string): string {
  return marked.parse(source, { async: false });
}

/**
 * French typography: the space before `: ; ? ! % »` and after `«` never breaks. Our documents
 * are written with plain spaces, which an editor shows; the page gets the non-breaking ones.
 */
export function french(source: string): string {
  return source.replace(/ ([:;?!%»])/g, "\u00a0$1").replace(/« /g, "«\u00a0");
}
