import type { Metadata } from "next";
import Link from "next/link";
import { link } from "@/components/styles";
import { fr } from "@/i18n/fr";

export const metadata: Metadata = {
  title: fr.report.title,
};

/** Where "Signaler" leads until the notice form exists (roadmap S15). */
export default function ReportPage() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.report.title}</h1>
      <p>{fr.report.placeholder}</p>
      <p>
        <Link href="/recherche" className={link}>
          {fr.report.back}
        </Link>
      </p>
    </main>
  );
}
