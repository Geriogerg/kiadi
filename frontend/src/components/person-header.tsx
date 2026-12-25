import Link from "next/link";
import { useId } from "react";
import { fr } from "@/i18n/fr";
import { formatSpoken } from "@/lib/format";
import type { PersonDetail } from "@/lib/paroles";
import { button, link, muted } from "@/components/styles";

const EXTERNAL = "noopener noreferrer external";

/**
 * The person's accounts on X, each a plain link to its page (ADR-0034 point 15): first those
 * the team checked (a tweet of one may be published without review), then those only Wikidata
 * gives, marked as not checked. Nothing when the person has none.
 */
function XAccounts({ accounts }: { accounts: PersonDetail["x_accounts"] }) {
  const titleId = useId();
  if (accounts.length === 0) return null;
  return (
    <div className="flex flex-col gap-1">
      <p id={titleId} className="font-medium">
        {fr.profile.xAccounts.title}
      </p>
      <ul aria-labelledby={titleId} className="flex list-none flex-col gap-1 text-sm">
        {accounts.map((account) => (
          <li key={account.handle}>
            <a
              href={`https://x.com/${encodeURIComponent(account.handle)}`}
              rel={EXTERNAL}
              className={link}
            >
              {fr.profile.xAccounts.handle(account.handle)}
            </a>
            {!account.checked && (
              <span className="text-muted">{fr.profile.xAccounts.unchecked}</span>
            )}
          </li>
        ))}
      </ul>
      <p className={muted}>
        <span>{fr.profile.xAccounts.help}</span>{" "}
        <Link href="/methodologie#tweets" className={link}>
          {fr.profile.xAccounts.method}
        </Link>
      </p>
    </div>
  );
}

/**
 * Who the profile is about: the name, the current party, every dated party and position (from
 * Wikidata, with the dates it knows), their accounts on X, and how much of the person the
 * corpus holds.
 */
export function PersonHeader({ person }: { person: PersonDetail }) {
  const { coverage } = person;
  const date = (value: string | null) => (value === null ? null : formatSpoken(value));
  return (
    <header className="flex max-w-3xl flex-col gap-3">
      <h1 className="text-4xl font-medium tracking-tight sm:text-5xl">{person.display_name}</h1>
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
      <XAccounts accounts={person.x_accounts} />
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
        <Link href={`/?personne=${encodeURIComponent(person.id)}`} className={button}>
          {fr.profile.search}
        </Link>
      </p>
    </header>
  );
}
