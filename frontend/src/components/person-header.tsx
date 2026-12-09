import Link from "next/link";
import { fr } from "@/i18n/fr";
import { formatSpoken } from "@/lib/format";
import type { PersonDetail } from "@/lib/paroles";
import { button, link, muted } from "@/components/styles";

const EXTERNAL = "noopener noreferrer external";

/**
 * Who the profile is about: the name, the current party, every dated party and position (from
 * Wikidata, with the dates it knows), and how much of the person the corpus holds.
 */
export function PersonHeader({ person }: { person: PersonDetail }) {
  const { coverage } = person;
  const date = (value: string | null) => (value === null ? null : formatSpoken(value));
  return (
    <header className="flex flex-col gap-3">
      <h1 className="text-3xl font-semibold tracking-tight">{person.display_name}</h1>
      {person.party !== null && <p>{fr.profile.party(person.party.label)}</p>}
      {person.affiliations.length > 0 && (
        <details>
          <summary className="cursor-pointer font-medium">{fr.profile.affiliations}</summary>
          <ul className="mt-2 flex list-disc flex-col gap-1 pl-5 text-sm">
            {person.affiliations.map((item, index) => (
              <li key={`${item.label}-${item.start ?? ""}-${index}`}>
                {item.label}
                {fr.profile.period(date(item.start), date(item.end))}
              </li>
            ))}
          </ul>
        </details>
      )}
      {person.wikidata_qid !== null && (
        <p className={muted}>
          {fr.profile.identitySource}{" "}
          <a
            href={`https://www.wikidata.org/wiki/${encodeURIComponent(person.wikidata_qid)}`}
            rel={EXTERNAL}
            className={link}
          >
            {fr.profile.wikidata}
          </a>
        </p>
      )}
      {coverage.statements === 0 ? (
        <p>{fr.profile.noCoverage}</p>
      ) : (
        <div>
          <p>
            {fr.profile.coverage(
              coverage.statements,
              coverage.passages,
              date(coverage.first_date),
              date(coverage.last_date),
            )}
          </p>
          <p className={muted}>{fr.profile.coverageHelp}</p>
        </div>
      )}
      <p>
        <Link href={`/recherche?personne=${encodeURIComponent(person.id)}`} className={button}>
          {fr.profile.search}
        </Link>
      </p>
    </header>
  );
}
