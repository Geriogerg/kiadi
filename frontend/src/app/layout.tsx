import type { Metadata } from "next";
import localFont from "next/font/local";
import Link from "next/link";
import type { ReactNode } from "react";
import { AccountNav, ContributeNav } from "@/components/account-nav";
import { MethodBanner } from "@/components/method-banner";
import { SiteFooter } from "@/components/site-footer";
import { navLink } from "@/components/styles";
import { fr } from "@/i18n/fr";
import "./globals.css";

// Served by the site itself (its licence: fonts/OFL.txt).
const newsreader = localFont({
  src: "./fonts/newsreader-latin.woff2",
  weight: "400 700",
  variable: "--font-newsreader",
  display: "swap",
});

export const metadata: Metadata = {
  // Page titles are built here and must never contain a user's hypothesis.
  title: { default: fr.app.name, template: `%s · ${fr.app.name}` },
  description: fr.app.tagline,
  // No page is indexable unless it opts in explicitly: every future route inherits this default.
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="fr" className={`${newsreader.variable} h-full antialiased`}>
      <body className="flex min-h-full flex-col">
        <a
          href="#contenu"
          className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-20 focus:rounded-sm focus:bg-background focus:px-3 focus:py-2"
        >
          {fr.app.skipToContent}
        </a>
        <header className="border-b border-border py-3">
          <nav
            aria-label={fr.nav.label}
            className="mx-auto flex max-w-5xl flex-wrap px-4 sm:px-6 items-baseline gap-x-6 gap-y-2"
          >
            <Link href="/" className="font-serif text-2xl font-semibold">
              {fr.app.name}
            </Link>
            <Link href="/personnes" className={navLink}>
              {fr.nav.persons}
            </Link>
            <ContributeNav />
            <Link href="/methodologie" className={navLink}>
              {fr.nav.methodology}
            </Link>
            <AccountNav />
          </nav>
        </header>
        {/* Permanent: how to read what the site shows (roadmap S12). */}
        <MethodBanner />
        <div id="contenu" tabIndex={-1} className="flex flex-1 flex-col">
          {children}
        </div>
        <SiteFooter />
      </body>
    </html>
  );
}
