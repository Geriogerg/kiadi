"use client";

import { useId, useState } from "react";
import { fr } from "@/i18n/fr";
import { around, type Around, type Turn } from "@/lib/context";
import { getStatement } from "@/lib/paroles";
import { muted, quietButton } from "@/components/styles";

type State =
  { kind: "idle" } | { kind: "loading" } | { kind: "loaded"; around: Around } | { kind: "error" };

/** The words of each speaker, in order, under a label ("Juste avant", "Juste après"). */
export function Turns({ label, turns }: { label: string; turns: Turn[] }) {
  if (turns.length === 0) return null;
  return (
    <div role="group" aria-label={label}>
      <p className={muted}>{label}</p>
      <ul className="mt-1 flex list-none flex-col gap-1 border-l-2 border-border pl-3 text-sm">
        {turns.map((turn, index) => (
          <li key={index}>
            <strong className="font-medium">{fr.context.speaker(turn.speaker)}</strong> {turn.text}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** "Voir le contexte": what was said just before and just after a passage, loaded when asked. */
export function PassageContext({
  statementId,
  passageId,
  rank,
}: {
  statementId: string;
  passageId: string;
  rank: number;
}) {
  const regionId = useId();
  const [open, setOpen] = useState(false);
  const [state, setState] = useState<State>({ kind: "idle" });

  async function load() {
    setState({ kind: "loading" });
    try {
      setState({ kind: "loaded", around: around(await getStatement(statementId), passageId) });
    } catch {
      setState({ kind: "error" });
    }
  }

  function toggle() {
    const opening = !open;
    setOpen(opening);
    if (opening && (state.kind === "idle" || state.kind === "error")) void load();
  }

  const found = state.kind === "loaded" ? state.around : null;
  return (
    <div className="contents">
      <button
        type="button"
        className={quietButton}
        aria-expanded={open}
        aria-controls={regionId}
        aria-label={open ? undefined : fr.context.showLabel(rank)}
        onClick={toggle}
      >
        {open ? fr.context.hide : fr.context.show}
      </button>
      <div id={regionId} className="order-last flex w-full flex-col gap-3" hidden={!open}>
        {open && state.kind === "loading" && <p className={muted}>{fr.context.loading}</p>}
        {open && state.kind === "error" && <p role="alert">{fr.context.error}</p>}
        {open && found !== null && (
          <>
            <Turns label={fr.context.before} turns={found.before} />
            <Turns label={fr.context.after} turns={found.after} />
            {found.before.length + found.after.length === 0 && (
              <p className={muted}>{fr.context.none}</p>
            )}
          </>
        )}
      </div>
    </div>
  );
}
