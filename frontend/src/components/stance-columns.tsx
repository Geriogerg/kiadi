"use client";

import { useEffect, useId, useState } from "react";
import { flushSync } from "react-dom";
import { fr } from "@/i18n/fr";
import { columns } from "@/lib/claim-state";
import type { ClaimPassage } from "@/lib/paroles";
import { PassageCard } from "@/components/passage-card";
import { muted } from "@/components/styles";
import { passageAnchor } from "@/components/summary-block";

type Side = "supports" | "contradicts";
type Name = Side | "nuanced" | "unclassified";

const SIDES: Side[] = ["supports", "contradicts"];
// min-w-0: a grid track never grows with its content, so both columns keep the same width. On a
// phone only, a side not chosen is hidden.
const column = "flex min-w-0 flex-col max-md:data-[shown=false]:hidden";
const TITLES: Record<Name, string> = {
  supports: "border-for text-for",
  contradicts: "border-against text-against",
  nuanced: "border-control",
  unclassified: "border-control",
};
const CHOSEN: Record<Side, string> = {
  supports: "aria-pressed:border-for aria-pressed:text-for",
  contradicts: "aria-pressed:border-against aria-pressed:text-against",
};

function Column({
  name,
  passages,
  queryId,
  shown,
}: {
  name: Name;
  passages: ClaimPassage[];
  queryId: string;
  /** Whether a phone shows it: said for "Pour" and "Contre" only. */
  shown?: boolean;
}) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className={column} data-shown={shown}>
      {/* On a phone, the switch above already says the side and its count. */}
      <div
        className={`flex items-baseline justify-between gap-3 border-b-3 pb-2 ${TITLES[name]} ${shown === undefined ? "" : "max-md:sr-only"}`}
      >
        <h2 id={headingId} className="text-2xl font-semibold">
          {fr.columns[name]}
        </h2>
        {passages.length > 0 && (
          <p className="text-sm font-medium">{fr.columns.count(passages.length)}</p>
        )}
      </div>
      <p className={`mt-2 ${muted}`}>{fr.columns.help[name]}</p>
      {passages.length === 0 ? (
        <p className="mt-4 rounded-sm border border-dashed border-control p-4">
          {fr.columns.empty}
        </p>
      ) : (
        <ol className="list-none divide-y divide-border">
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
 * off topic is not shown (it is counted in what was examined). On a phone, two buttons choose
 * which of the two sides is shown, each with its count (S36).
 */
export function StanceColumns({
  passages,
  queryId,
}: {
  passages: ClaimPassage[];
  queryId: string;
}) {
  const [side, setSide] = useState<Side>("supports");
  const listed = columns(passages);

  useEffect(() => {
    // A link of the page (a reference of the summary) may lead to a passage of the side a phone
    // hides: that side is shown first, then the passage takes the focus.
    function reveal() {
      const anchor = window.location.hash.slice(1);
      const target = passages.find((item) => passageAnchor(item.passage_id) === anchor);
      const holder = SIDES.find((name) => name === target?.label);
      if (holder === undefined) return;
      flushSync(() => setSide(holder));
      document.getElementById(anchor)?.focus();
    }
    window.addEventListener("hashchange", reveal);
    return () => window.removeEventListener("hashchange", reveal);
  }, [passages]);

  return (
    <div className="flex flex-col gap-10">
      <div>
        <div
          role="group"
          aria-label={fr.columns.switchLabel}
          className="mb-4 grid grid-cols-2 md:hidden"
        >
          {SIDES.map((name) => (
            <button
              key={name}
              type="button"
              aria-pressed={side === name}
              className={`border-b-3 border-border px-3 py-2 font-semibold text-muted ${CHOSEN[name]}`}
              onClick={() => setSide(name)}
            >
              {fr.columns.side(fr.columns[name], listed[name].length)}
            </button>
          ))}
        </div>
        <div className="grid grid-cols-1 gap-x-10 md:grid-cols-2">
          {SIDES.map((name) => (
            <Column
              key={name}
              name={name}
              passages={listed[name]}
              queryId={queryId}
              shown={side === name}
            />
          ))}
        </div>
      </div>
      {listed.nuanced.length > 0 && (
        <Column name="nuanced" passages={listed.nuanced} queryId={queryId} />
      )}
      {listed.unclassified.length > 0 && (
        <Column name="unclassified" passages={listed.unclassified} queryId={queryId} />
      )}
    </div>
  );
}
