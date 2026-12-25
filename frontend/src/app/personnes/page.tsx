import type { Metadata } from "next";
import Link from "next/link";
import { connection } from "next/server";
import { PersonDirectory } from "@/components/person-directory";
import { link } from "@/components/styles";
import { fr } from "@/i18n/fr";
import { getCoveredPersons, type CoveredPersons } from "@/lib/paroles";

export const metadata: Metadata = {
  title: fr.persons.title,
};

// Like a profile, the server renders the whole page before it answers: it reads without
// JavaScript.
export const instant = false;

function Listed({ covered }: { covered: CoveredPersons }) {
  const { persons, total } = covered;
  if (persons.length === 0) return <p>{fr.persons.empty}</p>;
  return (
    <>
      {total > persons.length && <p>{fr.persons.cut(persons.length, total)}</p>}
      <PersonDirectory persons={persons} />
    </>
  );
}

/** The directory: every person the site holds a statement of, the most covered first (S36). */
export default async function PersonsPage() {
  await connection(); // who is covered changes between two builds: asked at each visit
  const covered = await getCoveredPersons().catch(() => null);
  return (
    <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-6 px-4 py-10 sm:px-6">
      <h1 className="text-4xl font-medium tracking-tight">{fr.persons.title}</h1>
      <p className="max-w-2xl">{fr.persons.intro}</p>
      {covered === null ? <p role="alert">{fr.persons.error}</p> : <Listed covered={covered} />}
      <p>
        <Link href="/contribuer/personne" className={link}>
          {fr.persons.propose}
        </Link>
      </p>
    </main>
  );
}
