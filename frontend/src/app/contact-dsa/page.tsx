import type { Metadata } from "next";
import { LegalDocument } from "@/components/legal-document";
import { fr } from "@/i18n/fr";

export const metadata: Metadata = {
  title: fr.legal.titles["contact-dsa"],
};

/** How to report a content, what happens next, and who to write to (docs/legal/pages/contact-dsa.md, a draft until a lawyer read it). */
export default function ContactPage() {
  return <LegalDocument page="contact-dsa" />;
}
