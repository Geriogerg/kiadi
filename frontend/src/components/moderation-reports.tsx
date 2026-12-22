"use client";

// The open reports (S25c, ADR-0036): the priority categories first, then the oldest, each linked
// to the page where a moderator reads it and decides it. A list says what is reported and why in
// one word, never who reported nor what they wrote. Read with the session cookie of a moderator:
// the page itself is static.
import Link from "next/link";
import { useCallback, useState } from "react";
import { fr } from "@/i18n/fr";
import { formatDay } from "@/lib/format";
import type { ModerationFailure } from "@/lib/moderation";
import {
  listReports,
  type ReportCategory,
  type ReportItem,
  type ReportQueue,
  type ReportStatus,
} from "@/lib/paroles";
import { setSession } from "@/lib/session";
import { NoScript, useInBrowser } from "@/components/intake";
import { excerpt, ModerationList } from "@/components/moderation-lists";
import { ModerationRefused } from "@/components/moderation-refused";
import { link, muted, panel } from "@/components/styles";

const texts = fr.moderation.reports;
const CATEGORIES: Record<ReportCategory, string> = fr.report.categories;
export const REPORT_STATUSES: Record<ReportStatus, string> = texts.statuses;

function title(item: { statement: unknown; person_name: string | null }): string {
  if (item.statement === null) return texts.statementUnknown;
  return item.person_name === null ? texts.statementNoPerson : texts.statement(item.person_name);
}

function ReportEntry({ item }: { item: ReportItem }) {
  return (
    <li className={`${panel} flex flex-col gap-2`}>
      <Link href={`/moderation/signalement/${item.id}`} className={`${link} font-medium`}>
        {title(item)}
      </Link>
      <p>
        <strong className="font-medium">{CATEGORIES[item.category]}</strong>
        {item.priority && (
          <>
            {fr.separator}
            {texts.priority}
          </>
        )}
      </p>
      <p className={muted}>
        {texts.receivedOn(formatDay(item.created_at))}
        {fr.separator}
        {REPORT_STATUSES[item.status]}
      </p>
      {item.target_type === "passage" && <p className={muted}>{texts.passage}</p>}
      {item.statement !== null && (
        <blockquote
          lang={item.statement.language}
          className="border-l-4 border-border pl-3 [overflow-wrap:anywhere]"
        >
          {excerpt(item.statement.text)}
        </blockquote>
      )}
    </li>
  );
}

export function ModerationReports() {
  const inBrowser = useInBrowser();
  const [refusal, setRefusal] = useState<ModerationFailure | null>(null);

  const refused = useCallback((failure: ModerationFailure): void => {
    if (failure.kind === "signed-out") setSession(null);
    setRefusal(failure);
  }, []);

  if (!inBrowser) return <NoScript />;
  if (refusal !== null) return <ModerationRefused failure={refusal} />;
  return (
    <ModerationList<ReportItem, ReportQueue>
      title={texts.title}
      intro={texts.intro}
      loading={texts.loading}
      error={texts.error}
      empty={texts.empty}
      load={listReports}
      onRefused={refused}
      render={(item) => <ReportEntry item={item} />}
    />
  );
}
