import Link from "next/link";
import { useId } from "react";
import { fr } from "@/i18n/fr";
import type { Stats } from "@/lib/paroles";
import { link, muted, panel } from "@/components/styles";

const REASONS = ["budget", "error", "unavailable", "pending"] as const;

/** What the search examined, and the version of the method that produced the result. */
export function TransparencyStats({
  stats,
  methodVersion,
}: {
  stats: Stats | null;
  methodVersion: string | null;
}) {
  const headingId = useId();
  const lines: string[] = [];
  if (stats !== null) {
    lines.push(fr.stats.examined(stats.examined));
    if (stats.off_topic > 0) lines.push(fr.stats.offTopic(stats.off_topic));
    for (const reason of REASONS) {
      const count = stats.unclassified[reason] ?? 0;
      if (count > 0) lines.push(fr.stats.unclassified[reason](count));
    }
    if (stats.missing > 0) lines.push(fr.stats.missing(stats.missing));
  }
  return (
    <section aria-labelledby={headingId} className={panel}>
      <h2 id={headingId} className="text-lg font-semibold">
        {fr.stats.title}
      </h2>
      {lines.length > 0 && (
        <ul className="mt-2 list-disc pl-5 text-sm">
          {lines.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
      {methodVersion !== null && (
        <p className={`mt-2 ${muted}`}>
          {fr.stats.methodVersion}
          {fr.colon}
          <code>{methodVersion}</code>
          {fr.separator}
          <Link href="/methodologie" className={link}>
            {fr.stats.methodLink}
          </Link>
        </p>
      )}
    </section>
  );
}
