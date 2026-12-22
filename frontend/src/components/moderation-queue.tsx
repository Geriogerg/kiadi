"use client";

// The moderation queue (S25): the contributions the checks held for a person, oldest first,
// each with the codes of the checks that held it; then the persons contributors proposed, each
// with the Wikidata item it names; then the appeals of hidden statements (S25c). Each list loads
// and fails on its own (Q7); only a session that ended, or an account no longer a moderator's,
// takes the place of the whole queue. Read with the session cookie of a moderator: the page
// itself is static.
import Link from "next/link";
import { useCallback, useState } from "react";
import { fr } from "@/i18n/fr";
import { formatDay } from "@/lib/format";
import { codeInWords, type ModerationFailure } from "@/lib/moderation";
import {
  listHeldContributions,
  listProposedPersons,
  listStatementAppeals,
  type HeldItem,
  type HeldQueue,
  type ProposedPerson,
  type StatementAppeal,
} from "@/lib/paroles";
import { setSession } from "@/lib/session";
import { NoScript, useInBrowser } from "@/components/intake";
import { excerpt, ModerationList } from "@/components/moderation-lists";
import { ModerationRefused } from "@/components/moderation-refused";
import { link, muted, panel } from "@/components/styles";

const { queue, persons, appeals } = fr.moderation;

function Proposed({ handle, createdAt }: { handle: string; createdAt: string }) {
  return (
    <p className={muted}>
      {queue.proposedOn(formatDay(createdAt))} {queue.by(handle)}
    </p>
  );
}

function Item({ item }: { item: HeldItem }) {
  return (
    <li className={`${panel} flex flex-col gap-2`}>
      <Link href={`/moderation/contribution/${item.id}`} className={`${link} font-medium`}>
        {item.person === null ? queue.statementNoPerson : queue.statement(item.person.name)}
      </Link>
      <Proposed handle={item.contributor_handle} createdAt={item.created_at} />
      {item.appealed && <p className="font-medium">{queue.appealed}</p>}
      {item.account_deleted && <p className="font-medium">{queue.accountDeleted}</p>}
      <blockquote className="border-l-4 border-border pl-3 [overflow-wrap:anywhere]">
        {excerpt(item.text)}
      </blockquote>
      <div>
        <p className="font-medium">{queue.heldFor}</p>
        <ul className="list-disc pl-6">
          {item.held_for.map((code) => (
            <li key={code}>{codeInWords(code)}</li>
          ))}
        </ul>
      </div>
    </li>
  );
}

function PersonItem({ item }: { item: ProposedPerson }) {
  const { proposed_person: proposal } = item;
  return (
    <li className={`${panel} flex flex-col gap-2`}>
      <Link href={`/moderation/personne/${item.id}`} className={`${link} font-medium`}>
        {persons.name(proposal.name)}
      </Link>
      <Proposed handle={item.contributor_handle} createdAt={item.created_at} />
      {item.appealed && <p className="font-medium">{queue.appealed}</p>}
      {item.account_deleted && <p className="font-medium">{queue.accountDeleted}</p>}
      <p className="[overflow-wrap:anywhere]">{proposal.public_role}</p>
      <p>{proposal.wikidata_qid === null ? persons.noQid : persons.qid(proposal.wikidata_qid)}</p>
      {item.known !== null && <p className="font-medium">{persons.known(item.known.name)}</p>}
    </li>
  );
}

function AppealItem({ item }: { item: StatementAppeal }) {
  return (
    <li className={`${panel} flex flex-col gap-2`}>
      <Link href={`/moderation/recours/${item.id}`} className={`${link} font-medium`}>
        {item.person_name === null
          ? appeals.statementNoPerson
          : appeals.statement(item.person_name)}
      </Link>
      <p className={muted}>
        {item.contested.decided_at !== null &&
          `${appeals.hiddenOn(formatDay(item.contested.decided_at))} `}
        {appeals.sentOn(formatDay(item.created_at))}
      </p>
      <blockquote
        lang={item.statement.language}
        className="border-l-4 border-border pl-3 [overflow-wrap:anywhere]"
      >
        {excerpt(item.statement.text)}
      </blockquote>
    </li>
  );
}

function NotShown({ held }: { held: HeldQueue }) {
  if (held.held_imports === 0 && held.waiting_replies === 0) return null;
  return (
    <div className={muted}>
      {held.held_imports > 0 && <p>{queue.heldImports(held.held_imports)}</p>}
      {held.waiting_replies > 0 && <p>{queue.waitingReplies(held.waiting_replies)}</p>}
    </div>
  );
}

export function ModerationQueue() {
  const inBrowser = useInBrowser();
  const [refusal, setRefusal] = useState<ModerationFailure | null>(null);

  const refused = useCallback((failure: ModerationFailure): void => {
    if (failure.kind === "signed-out") setSession(null);
    setRefusal(failure);
  }, []);

  if (!inBrowser) return <NoScript />;
  if (refusal !== null) return <ModerationRefused failure={refusal} />;
  return (
    <div className="flex flex-col gap-10">
      <ModerationList<HeldItem, HeldQueue>
        title={queue.title}
        intro={queue.intro}
        loading={queue.loading}
        error={queue.error}
        empty={queue.empty}
        load={listHeldContributions}
        onRefused={refused}
        render={(item) => <Item item={item} />}
        footer={(first) => <NotShown held={first} />}
      />
      <ModerationList
        title={persons.title}
        intro={persons.intro}
        loading={persons.loading}
        error={persons.error}
        empty={persons.empty}
        load={listProposedPersons}
        onRefused={refused}
        render={(item: ProposedPerson) => <PersonItem item={item} />}
      />
      <ModerationList
        title={appeals.title}
        intro={appeals.intro}
        loading={appeals.loading}
        error={appeals.error}
        empty={appeals.empty}
        load={listStatementAppeals}
        onRefused={refused}
        render={(item: StatementAppeal) => <AppealItem item={item} />}
      />
    </div>
  );
}
