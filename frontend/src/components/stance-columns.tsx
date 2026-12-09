import { useId } from "react";
import { fr } from "@/i18n/fr";
import { columns } from "@/lib/claim-state";
import type { ClaimPassage } from "@/lib/paroles";
import { PassageCard } from "@/components/passage-card";
import { muted } from "@/components/styles";

type Name = "supports" | "contradicts" | "nuanced" | "unclassified";

// min-w-0: a grid track never grows with its content, so both columns keep the same width.
const column = "flex min-w-0 flex-col gap-3";

function Column({
  name,
  passages,
  queryId,
}: {
  name: Name;
  passages: ClaimPassage[];
  queryId: string;
}) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className={column}>
      <div>
        <h2 id={headingId} className="text-xl font-semibold">
          {fr.columns[name]}
        </h2>
        <p className={muted}>
          {passages.length > 0 && <span>{fr.columns.count(passages.length)}</span>}{" "}
          {fr.columns.help[name]}
        </p>
      </div>
      {passages.length === 0 ? (
        <p className="rounded-lg border border-dashed border-control p-4">{fr.columns.empty}</p>
      ) : (
        <ol className="flex list-none flex-col gap-3">
          {passages.map((passage) => (
            <li key={passage.passage_id}>
              <PassageCard passage={passage} queryId={queryId} />
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

/**
 * The passages of a search under their label: "Pour" and "Contre" side by side, always both and
 * of the same width, even empty; "Nuancé" below, then the passages left unclassified. A passage
 * off topic is not shown (it is counted in what was examined).
 */
export function StanceColumns({
  passages,
  queryId,
}: {
  passages: ClaimPassage[];
  queryId: string;
}) {
  const shown = columns(passages);
  return (
    <div className="flex flex-col gap-8">
      <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
        <Column name="supports" passages={shown.supports} queryId={queryId} />
        <Column name="contradicts" passages={shown.contradicts} queryId={queryId} />
      </div>
      {shown.nuanced.length > 0 && (
        <Column name="nuanced" passages={shown.nuanced} queryId={queryId} />
      )}
      {shown.unclassified.length > 0 && (
        <Column name="unclassified" passages={shown.unclassified} queryId={queryId} />
      )}
    </div>
  );
}
