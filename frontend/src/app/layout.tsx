import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";
import { AccountNav } from "@/components/account-nav";
import { MethodBanner } from "@/components/method-banner";
import { SiteFooter } from "@/components/site-footer";
import { link } from "@/components/styles";
import { fr } from "@/i18n/fr";
import "./globals.css";

export const metadata: Metadata = {
  // Page titles are built here and must never contain a user's hypothesis.
  title: { default: fr.app.name, template: `%s · ${fr.app.name}` },
  description: fr.app.tagline,
  // No page is indexable unless it opts in explicitly: every future route inherits this default.
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="fr" className="h-full antialiased">
      <body className="flex min-h-full flex-col">
        <a
          href="#contenu"
          className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-20 focus:rounded-md focus:bg-background focus:px-3 focus:py-2"
        >
          {fr.app.skipToContent}
        </a>
        <header className="border-b border-border px-6 py-3">
          <nav aria-label={fr.nav.label} className="mx-auto flex max-w-5xl items-baseline gap-6">
            <Link href="/" className="text-lg font-semibold">
              {fr.app.name}
            </Link>
            <Link href="/recherche" className={link}>
              {fr.nav.search}
            </Link>
            <Link href="/contribuer" className={link}>
              {fr.nav.contribute}
            </Link>
            <Link href="/methodologie" className={link}>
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
