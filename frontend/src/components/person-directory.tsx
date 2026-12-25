import Link from "next/link";
import { fr } from "@/i18n/fr";
import type { CoveredPerson } from "@/lib/paroles";
import { muted } from "@/components/styles";

/** The persons the site covers (S36): each name leads to their profile. */
export function PersonDirectory({ persons }: { persons: CoveredPerson[] }) {
  return (
    <ul className="grid list-none grid-cols-1 gap-x-8 sm:grid-cols-2 md:grid-cols-3">
      {persons.map((person) => (
        <li key={person.id} className="border-t border-border py-3">
          <Link
            href={`/personne/${encodeURIComponent(person.id)}`}
            className="font-serif text-lg font-semibold underline-offset-4 hover:underline"
          >
            {person.display_name}
          </Link>
          <p className={muted}>
            {person.party !== null && `${person.party.label}${fr.separator}`}
            {fr.persons.statements(person.statements)}
          </p>
        </li>
      ))}
    </ul>
  );
}
