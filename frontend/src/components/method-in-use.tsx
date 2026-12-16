"use client";

import { useEffect, useId, useState } from "react";
import { fr } from "@/i18n/fr";
import { formatPercent } from "@/lib/format";
import { getMethodology, type Method, type Methodology } from "@/lib/paroles";
import { muted, panel } from "@/components/styles";

type State = { kind: "loading" } | { kind: "error" } | { kind: "loaded"; found: Methodology };

const live = fr.methodology.live;

function system(model: Method["stance"]): string {
  if (model === null) return live.none;
  // An NLI model follows no prompt: its version is that of its thresholds (ADR-0030).
  if (model.engine === "nli") return live.nli(model.engine_version, model.prompt_version);
  return live.system(model.engine, model.engine_version, model.prompt_version);
}

function rows(version: string | null, method: Method): [string, string][] {
  return [
    [live.version, version ?? live.none],
    [live.retrieval, method.retrieval],
    [live.embedder, method.embedder],
    [live.reranker, method.reranker ?? live.none],
    [live.passages, String(method.passages)],
    [live.minWords, live.words(method.min_statement_words)],
    [live.stance, system(method.stance)],
    [
      live.minConfidence,
      method.min_confidence === null
        ? live.none
        : formatPercent(method.min_confidence, { ratio: true }),
    ],
    [live.conclusion, method.conclusion],
    [live.conclusionMinimum, String(method.conclusion_minimum)],
    [live.summary, system(method.summary)],
  ];
}

/**
 * The search method the server uses now, read from the API: models, prompt versions and
 * thresholds (roadmap S13). The text of the methodology says how they are used.
 */
export function MethodInUse() {
  const titleId = useId();
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    getMethodology(controller.signal).then(
      (found) => setState({ kind: "loaded", found }),
      () => {
        if (!controller.signal.aborted) setState({ kind: "error" });
      },
    );
    return () => controller.abort();
  }, []);

  const method = state.kind === "loaded" ? state.found.method : null;
  return (
    <section aria-labelledby={titleId} className={`${panel} flex flex-col gap-3`}>
      <h2 id={titleId} className="text-xl font-semibold">
        {live.title}
      </h2>
      <p className={muted}>{live.intro}</p>
      {state.kind === "loading" && <p role="status">{live.loading}</p>}
      {state.kind === "error" && <p role="alert">{live.error}</p>}
      {state.kind === "loaded" && method === null && <p>{live.unavailable}</p>}
      {state.kind === "loaded" && method !== null && (
        <dl className="grid grid-cols-1 gap-x-4 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
          {rows(state.found.method_version, method).map(([name, value]) => (
            <div key={name} className="contents">
              <dt className="text-muted">{name}</dt>
              <dd className="font-mono [overflow-wrap:anywhere]">{value}</dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}
