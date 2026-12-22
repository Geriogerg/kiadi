// What the decision pages of the moderation share (S25): a titled section, the decisions taken,
// and the two reasons every decision carries.
import { useId, type ReactNode } from "react";
import { fr } from "@/i18n/fr";
import { formatDay } from "@/lib/format";
import { REASON_MAX_CHARS } from "@/lib/moderation";
import type {
  Attestation,
  ModerationActionKind,
  ModerationAppeal,
  ReviewDecision,
} from "@/lib/paroles";
import { Rows } from "@/components/definition-rows";
import { control, muted, panel } from "@/components/styles";

const { moderation } = fr;
const { item: texts } = moderation;
const ATTESTATIONS: Record<Attestation, string> = moderation.attestations;
const ACTIONS: Record<ModerationActionKind, string> = moderation.actions;

export function Section({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={`${id}-title`} className="flex flex-col gap-3">
      <h2 id={`${id}-title`} className="text-xl font-semibold">
        {title}
      </h2>
      {children}
    </section>
  );
}

/** The decisions already taken, each with its facts, its ground and what was attested. */
export function Decisions({ decisions }: { decisions: ReviewDecision[] }) {
  if (decisions.length === 0) return null;
  return (
    <Section title={texts.decisions}>
      <ul className="flex list-none flex-col gap-3">
        {decisions.map((decision) => {
          const rows: [string, ReactNode][] = [
            [
              fr.contribution.panel.decision.facts,
              <span key="facts" className="whitespace-pre-line">
                {decision.facts}
              </span>,
            ],
            [
              fr.contribution.panel.decision.ground,
              <span key="ground" className="whitespace-pre-line">
                {decision.ground}
              </span>,
            ],
          ];
          if (decision.attestations.length > 0) {
            rows.push([
              texts.attested,
              <ul key="attested" className="list-disc pl-6">
                {decision.attestations.map((attestation) => (
                  <li key={attestation}>{ATTESTATIONS[attestation]}</li>
                ))}
              </ul>,
            ]);
          }
          return (
            <li key={decision.id} className={`${panel} flex flex-col gap-2`}>
              <p className="font-medium">
                {ACTIONS[decision.action]}
                {decision.decided_at !== null && `${fr.separator}${formatDay(decision.decided_at)}`}
              </p>
              <Rows rows={rows} />
            </li>
          );
        })}
      </ul>
    </Section>
  );
}

/**
 * The contributor's appeal (S25c): the decision it contests, when it was sent, and why; the
 * next decision answers it, as `answer` says (a refusal's by default).
 */
export function ContributorAppeal({
  appeal,
  decisions,
  answer = moderation.appeal.answer,
}: {
  appeal: ModerationAppeal;
  decisions: ReviewDecision[];
  answer?: string;
}) {
  const contested = decisions.find((decision) => decision.id === appeal.decision_id);
  return (
    <Section title={moderation.appeal.title}>
      <div className={`${panel} flex flex-col gap-2`}>
        <p className={muted}>
          {contested?.decided_at != null &&
            `${moderation.appeal.contests(formatDay(contested.decided_at))} `}
          {moderation.appeal.sentOn(formatDay(appeal.created_at))}
        </p>
        <p className="whitespace-pre-line">{appeal.explanation}</p>
        <p className="font-medium">{answer}</p>
      </div>
    </Section>
  );
}

/** The facts and the ground of a decision: both are sent with it to the contributor. */
export function ReasonFields({
  facts,
  ground,
  onFacts,
  onGround,
  hints = { facts: texts.factsHint, ground: texts.groundHint },
}: {
  facts: string;
  ground: string;
  onFacts: (facts: string) => void;
  onGround: (ground: string) => void;
  /** Who reads each reason, when it is not only the contributor of a proposal. */
  hints?: { facts: string; ground: string };
}) {
  const id = useId();
  return (
    <>
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-facts`} className="font-medium">
          {texts.facts}
        </label>
        <p id={`${id}-facts-hint`} className={muted}>
          {hints.facts}
        </p>
        <textarea
          id={`${id}-facts`}
          className={control}
          rows={4}
          maxLength={REASON_MAX_CHARS}
          aria-required
          aria-describedby={`${id}-facts-hint`}
          value={facts}
          onChange={(event) => onFacts(event.target.value)}
        />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-ground`} className="font-medium">
          {texts.ground}
        </label>
        <p id={`${id}-ground-hint`} className={muted}>
          {hints.ground}
        </p>
        <textarea
          id={`${id}-ground`}
          className={control}
          rows={2}
          maxLength={REASON_MAX_CHARS}
          aria-required
          aria-describedby={`${id}-ground-hint`}
          value={ground}
          onChange={(event) => onGround(event.target.value)}
        />
      </div>
    </>
  );
}
