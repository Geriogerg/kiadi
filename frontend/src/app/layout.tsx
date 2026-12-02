import type { Metadata } from "next";
import type { ReactNode } from "react";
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
      <body className="flex min-h-full flex-col">{children}</body>
    </html>
  );
}
