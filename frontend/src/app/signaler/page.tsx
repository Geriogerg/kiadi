import type { Metadata } from "next";
import Link from "next/link";
import { ReportForm } from "@/components/report-form";
import { link } from "@/components/styles";
import { fr } from "@/i18n/fr";

// A fixed title: nothing of the content reported goes into it. Not indexed (root layout).
export const metadata: Metadata = {
  title: fr.report.title,
};

/**
 * "Signaler": the notice form (roadmap S15). The content it is about comes from the address
 * (`?passage=<id>` from a search result, `?parole=<id>` from the page of a statement), read by
 * the form in the browser: the page itself is static.
 */
export default function ReportPage() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.report.title}</h1>
      <p>{fr.report.intro}</p>
      <ul className="flex list-none flex-col gap-1">
        <li>
          <Link href="/contact-dsa" className={link}>
            {fr.report.procedure}
          </Link>
        </li>
        <li>
          <Link href="/confidentialite#signalement" className={link}>
            {fr.report.privacy}
          </Link>
        </li>
      </ul>
      <ReportForm />
    </main>
  );
}
