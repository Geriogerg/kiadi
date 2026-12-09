import type { Metadata } from "next";
import { LegalDocument } from "@/components/legal-document";
import { fr } from "@/i18n/fr";

export const metadata: Metadata = {
  title: fr.legal.titles["confidentialite"],
};

/** What the site records, and why (docs/legal/pages/confidentialite.md, a draft until a lawyer read it). */
export default function PrivacyPage() {
  return <LegalDocument page="confidentialite" />;
}
