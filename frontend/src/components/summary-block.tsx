"use client";

import { useId } from "react";
import { fr } from "@/i18n/fr";
import type { ClaimPassage, Summary } from "@/lib/paroles";
import { link, muted, panel } from "@/components/styles";

/** The id of a passage card on the page: a summary reference links to it. */
export function passageAnchor(passageId: string): string {
  return `passage-${passageId}`;
}

interface Sentence {
  text: string;
  references: { passageId: string; rank: number }[];
}

/**
 * The sentences that rest only on passages shown on the page, with the rank of each passage
 * cited. The API already refuses a summary citing anything else (ADR-0010); a sentence that
 * would cite a passage not shown, or none, is left out here too.
 */
function shownSentences(summary: Summary, passages: ClaimPassage[]): Sentence[] {
  const ranks = new Map(
    passages
      .filter((item) => item.label !== null && item.label !== "off_topic")
      .map((item) => [item.passage_id, item.rank]),
  );
  const shown: Sentence[] = [];
  for (const sentence of summary.sentences) {
    const references = sentence.passage_ids.map((passageId) => ({
      passageId,
      rank: ranks.get(passageId),
    }));
    if (references.length === 0) continue;
    if (references.some((reference) => reference.rank === undefined)) continue;
    shown.push({ text: sentence.text, references: references as Sentence["references"] });
  }
  return shown;
}

/**
 * The summary of a search: written by a model from the passages shown only, each sentence with
 * links to the passages it rests on. `null`: not written yet.
 */
export function SummaryBlock({
  summary,
  passages,
}: {
  summary: Summary | null;
  passages: ClaimPassage[];
}) {
  const headingId = useId();
  const sentences = summary === null ? [] : shownSentences(summary, passages);
  return (
    <section aria-labelledby={headingId} className={panel}>
      <h2 id={headingId} className="text-lg font-semibold">
        {fr.summary.title}
      </h2>
      {summary === null && <p className={`mt-2 ${muted}`}>{fr.summary.pending}</p>}
      {summary !== null && sentences.length === 0 && (
        <p className="mt-2">
          {summary.reason === null ? fr.summary.none : fr.summary.reasons[summary.reason]}
        </p>
      )}
      {sentences.length > 0 && (
        <>
          <ul className="mt-2 flex list-none flex-col gap-2">
            {sentences.map((sentence, index) => (
              <li key={index}>
                {sentence.text}{" "}
                <span className="whitespace-nowrap">
                  {sentence.references.map((reference) => (
                    <a
                      key={reference.passageId}
                      href={`#${passageAnchor(reference.passageId)}`}
                      aria-label={fr.summary.reference(reference.rank)}
                      className={`${link} mx-0.5 inline-block min-w-6 text-center text-sm`}
                      onClick={() =>
                        document.getElementById(passageAnchor(reference.passageId))?.focus()
                      }
                    >
                      {fr.summary.referenceMark(reference.rank)}
                    </a>
                  ))}
                </span>
              </li>
            ))}
          </ul>
          <p className={`mt-3 ${muted}`}>{fr.summary.generated}</p>
        </>
      )}
    </section>
  );
}
