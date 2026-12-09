import type { Metadata } from "next";
import Link from "next/link";
import { link } from "@/components/styles";
import { fr } from "@/i18n/fr";

export const metadata: Metadata = {
  title: fr.methodology.title,
};

export default function MethodologyPage() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.methodology.title}</h1>
      <p>{fr.methodology.placeholder}</p>
      {/* The conclusion of a search links here ("Voir la formule"). */}
      <section id="conclusion" aria-labelledby="conclusion-title" className="flex flex-col gap-3">
        <h2 id="conclusion-title" className="text-xl font-semibold">
          {fr.methodology.conclusionTitle}
        </h2>
        {fr.methodology.conclusionFormula.map((paragraph) => (
          <p key={paragraph}>{paragraph}</p>
        ))}
      </section>
      <p>
        <Link href="/" className={link}>
          {fr.methodology.backHome}
        </Link>
      </p>
    </main>
  );
}
