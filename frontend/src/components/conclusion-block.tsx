import Link from "next/link";
import { useId } from "react";
import { fr } from "@/i18n/fr";
import { formatPercent } from "@/lib/format";
import type { Conclusion } from "@/lib/paroles";
import { link, muted } from "@/components/styles";

// The white between the two parts of the bar, out of 100.
const GAP = 0.6;

function headline(conclusion: Conclusion): string {
  const percent = formatPercent(conclusion.share_percent);
  if (conclusion.majority === "supports") return fr.conclusion.majority.supports(percent);
  if (conclusion.majority === "contradicts") return fr.conclusion.majority.contradicts(percent);
  return fr.conclusion.tie(percent);
}

/**
 * The share of the API as a bar, "pour" on the left (S36). An image of the words above it: hidden
 * from a screen reader. Drawn in SVG: the content security policy refuses a width in a `style`.
 */
function Bar({ conclusion }: { conclusion: Conclusion }) {
  const share = conclusion.share_percent;
  const supports = conclusion.majority === "contradicts" ? 100 - share : share;
  const split = supports > 0 && supports < 100 ? GAP / 2 : 0;
  const start = supports + split;
  return (
    <svg
      viewBox="0 0 100 4"
      preserveAspectRatio="none"
      aria-hidden="true"
      className="my-3 block h-3 w-full"
    >
      {supports > 0 && <rect x={0} width={supports - split} height={4} className="fill-for" />}
      {supports < 100 && <rect x={start} width={100 - start} height={4} className="fill-against" />}
    </svg>
  );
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
    <section
      aria-labelledby={headingId}
      className="border-y border-t-2 border-border border-t-foreground py-4"
    >
      <h2 id={headingId} className="sr-only">
        {fr.conclusion.title}
      </h2>
      {conclusion === undefined && <p className={muted}>{fr.conclusion.pending}</p>}
      {conclusion === null && <p>{fr.conclusion.none}</p>}
      {conclusion && counts && (
        <>
          <div className="flex flex-wrap items-baseline gap-x-4">
            <p className="font-serif text-3xl font-semibold sm:text-4xl">{headline(conclusion)}</p>
            {side !== null && (
              <p>{fr.conclusion.share(counts[side], counts.supports + counts.contradicts)}</p>
            )}
          </div>
          <Bar conclusion={conclusion} />
          <ul
            aria-label={fr.conclusion.sides}
            className="flex list-none justify-between text-sm font-semibold"
          >
            <li className="text-for">{fr.conclusion.side(fr.columns.supports, counts.supports)}</li>
            <li className="text-against">
              {fr.conclusion.side(fr.columns.contradicts, counts.contradicts)}
            </li>
          </ul>
          {counts.nuanced > 0 && (
            <p className="mt-2 text-sm">{fr.conclusion.nuanced(counts.nuanced)}</p>
          )}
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
