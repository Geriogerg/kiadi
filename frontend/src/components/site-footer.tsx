import Link from "next/link";
import { link } from "@/components/styles";
import { fr } from "@/i18n/fr";
import { LEGAL_PAGES } from "@/lib/legal";

/**
 * The foot of every page (roadmap S15): the methodology, then the legal pages, the last of
 * which tells how to report a content and who to write to.
 */
export function SiteFooter() {
  return (
    <footer className="border-t border-border py-4">
      <nav
        aria-label={fr.footer.label}
        className="mx-auto flex max-w-5xl flex-wrap px-4 sm:px-6 gap-x-6 gap-y-2 text-sm"
      >
        <Link href="/methodologie" className={link}>
          {fr.footer.methodology}
        </Link>
        {LEGAL_PAGES.map((page) => (
          <Link key={page} href={`/${page}`} className={link}>
            {fr.legal.titles[page]}
          </Link>
        ))}
      </nav>
    </footer>
  );
}
