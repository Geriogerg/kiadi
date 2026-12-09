import type { Metadata } from "next";
import { LegalDocument } from "@/components/legal-document";
import { fr } from "@/i18n/fr";

export const metadata: Metadata = {
  title: fr.legal.titles["mentions-legales"],
};

/** Who publishes and hosts the site (docs/legal/pages/mentions-legales.md, a draft until a lawyer read it). */
export default function LegalNoticePage() {
  return <LegalDocument page="mentions-legales" />;
}
