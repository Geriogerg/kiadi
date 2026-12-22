import type { Metadata } from "next";
import Link from "next/link";
import { ImportForm } from "@/components/import-form";
import { link } from "@/components/styles";
import { fr } from "@/i18n/fr";
import { termsVersion } from "@/lib/terms";

// A fixed title: nothing sent goes into it. Not indexed (root layout).
export const metadata: Metadata = {
  title: fr.importer.title,
};

/**
 * "Importer un jeu" (roadmap S37, ADR-0037): an importer's account sends a file of entries. The
 * version of the CGU is read from the document this build shows: an account on an older one
 * accepts it here.
 */
export default function ImportPage() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.importer.title}</h1>
      <p>{fr.importer.intro}</p>
      <p>
        <Link href="/contribuer/regles" className={link}>
          {fr.importer.rules}
        </Link>
      </p>
      <ImportForm termsVersion={termsVersion()} />
    </main>
  );
}
