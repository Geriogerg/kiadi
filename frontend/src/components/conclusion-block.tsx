import Link from "next/link";
import { useId } from "react";
import { fr } from "@/i18n/fr";
import { formatPercent } from "@/lib/format";
import type { Conclusion } from "@/lib/paroles";
import { link, muted, panel } from "@/components/styles";

function headline(conclusion: Conclusion): string {
  const percent = formatPercent(conclusion.share_percent);
  if (conclusion.majority === "supports") return fr.conclusion.majority.supports(percent);
  if (conclusion.majority === "contradicts") return fr.conclusion.majority.contradicts(percent);
  return fr.conclusion.tie(percent);
}

/**
 * The conclusion of a search, as the API computed it from the labels shown (ADR-0010): never a
 * text written by a model, and nothing is computed here. `undefined`: not known yet; `null`:
 * too few passages to conclude.
 */
export function ConclusionBlock({ conclusion }: { conclusion: Conclusion | null | undefined }) {
  const headingId = useId();
  const counts = conclusion?.counts;
  const side =
    conclusion?.majority === "supports" || conclusion?.majority === "contradicts"
      ? conclusion.majority
      : null;
  return (
    <section aria-labelledby={headingId} className={panel}>
      <h2 id={headingId} className="text-lg font-semibold">
        {fr.conclusion.title}
      </h2>
      {conclusion === undefined && <p className={`mt-2 ${muted}`}>{fr.conclusion.pending}</p>}
      {conclusion === null && <p className="mt-2">{fr.conclusion.none}</p>}
      {conclusion && counts && (
        <>
          <p className="mt-2 text-3xl font-semibold">{headline(conclusion)}</p>
          {side !== null && (
            <p className="text-lg">
              {fr.conclusion.share(counts[side], counts.supports + counts.contradicts)}
            </p>
          )}
          <p className="mt-2">
            {fr.conclusion.counts(counts.supports, counts.contradicts, counts.nuanced)}
          </p>
        </>
      )}
      <p className={`mt-2 ${muted}`}>
        {conclusion !== undefined && <span>{fr.conclusion.computed}</span>}{" "}
        <Link href="/methodologie#conclusion" className={link}>
          {fr.conclusion.formulaLink}
        </Link>
      </p>
    </section>
  );
}
