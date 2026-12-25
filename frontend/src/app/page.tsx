import Link from "next/link";
import { connection } from "next/server";
import { Suspense, useId } from "react";
import { PersonDirectory } from "@/components/person-directory";
import { SearchForm } from "@/components/search-form";
import { link } from "@/components/styles";
import { fr } from "@/i18n/fr";
import { getCoveredPersons, type CoveredPersons as Covered } from "@/lib/paroles";

// Two rows of three.
const PERSONS_SHOWN = 6;

function Persons({ covered }: { covered: Covered }) {
  const titleId = useId();
  return (
    <section aria-labelledby={titleId} className="flex flex-col gap-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <h2 id={titleId} className="text-2xl font-semibold">
          {fr.home.persons}
        </h2>
        <Link href="/personnes" className={`${link} text-sm`}>
          {fr.home.allPersons(covered.total)}
        </Link>
      </div>
      <PersonDirectory persons={covered.persons} />
    </section>
  );
}

/** The most covered persons; nothing if the API cannot say: the form does not need them. */
export async function CoveredPersons() {
  await connection(); // asked at each visit, never while the site is built
  const covered = await getCoveredPersons({ limit: PERSONS_SHOWN }).catch(() => null);
  return covered === null || covered.persons.length === 0 ? null : <Persons covered={covered} />;
}

/** The home page is the search (S36): the form at once, then who the site covers. */
export default function HomePage() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-10 px-4 py-10 sm:px-6 sm:py-14">
      <div className="flex flex-col gap-4">
        <h1 className="text-4xl font-medium tracking-tight sm:text-5xl">{fr.home.title}</h1>
        <p className="text-lg text-muted">{fr.home.intro}</p>
      </div>
      <SearchForm />
      <Suspense fallback={null}>
        <CoveredPersons />
      </Suspense>
    </main>
  );
}
