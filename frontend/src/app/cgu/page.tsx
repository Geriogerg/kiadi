import type { Metadata } from "next";
import { LegalDocument } from "@/components/legal-document";
import { fr } from "@/i18n/fr";

export const metadata: Metadata = {
  title: fr.legal.titles["cgu"],
};

/** What the site does, what is automated in it, how it is moderated (docs/legal/pages/cgu.md, a draft until a lawyer read it). */
export default function TermsPage() {
  return <LegalDocument page="cgu" />;
}
