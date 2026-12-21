"use client";

// A proposed person, as a moderator reads and decides it (S25, ADR-0036): what the contributor
// proposed, then the Wikidata item the moderator names, read now. Only a human's item, not yet
// a person of the site, is accepted, under one of its labels and a kind the moderator chooses.
// A refusal needs no reading. Both carry the facts and the ground. Read with the session cookie
// of a moderator: the page is static.
import Link from "next/link";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { fr } from "@/i18n/fr";
import { formatDay, formatSpoken } from "@/lib/format";
import { moderationFailure, type ModerationFailure } from "@/lib/moderation";
import {
  acceptPerson,
  ApiError,
  getProposedPerson,
  previewPerson,
  rejectPerson,
  type PersonKind,
  type PersonPreview,
  type PersonRefusal,
  type ProposedPerson,
} from "@/lib/paroles";
import { setSession } from "@/lib/session";
import { Rows, SourceLink } from "@/components/definition-rows";
import { NoScript, useInBrowser } from "@/components/intake";
import { ContributorAppeal, Decisions, ReasonFields, Section } from "@/components/moderation-parts";
import { ModerationRefused } from "@/components/moderation-refused";
import { button, control, link, muted, panel, quietButton } from "@/components/styles";

const { moderation } = fr;
const { person: texts, item: decision } = moderation;
const KINDS: Record<PersonKind, string> = texts.kinds;
const REFUSALS: Record<PersonRefusal, string> = texts.refusals;
const QID = /^Q[1-9][0-9]*$/;
const EXTERNAL = "noopener noreferrer external";

type State = { kind: "loading" } | ModerationFailure | { kind: "ready"; item: ProposedPerson };

/** What the last decision sent from this page became. */
type Outcome =
  { kind: "accepted"; personId: string | null } | { kind: "rejected" } | { kind: "conflict" };

/** A failure shown under the decision; with the person the site already shows, if any. */
type Failure = { message: string; personId: string | null };

/** The API's word for an item whose Assembly reference is another person's. */
const REFERENCE_TAKEN = "an_reference_taken";
/** The API's word for an item whose Assembly reference changed since it was read. */
const ITEM_CHANGED = "item_changed";

function wikidataUrl(qid: string): string {
  return `https://www.wikidata.org/wiki/${encodeURIComponent(qid)}`;
}

function isRefusal(code: string): code is PersonRefusal {
  return Object.hasOwn(REFUSALS, code);
}

/** Whether an acceptance can be sent on what Wikidata says of the item. */
function acceptable(read: PersonPreview): boolean {
  return (
    read.in_wikidata &&
    read.human &&
    read.known === null &&
    read.reference_known === null &&
    read.names.length > 0
  );
}

/** The Assembly's own page of a member's reference (Wikidata's formatter URL of P4123). */
function assemblyUrl(reference: string): string {
  return `https://www.assemblee-nationale.fr/dyn/deputes/${encodeURIComponent(reference)}`;
}

function Proposal({ item }: { item: ProposedPerson }) {
  const { rows } = fr.contribution.person;
  const proposal = item.proposed_person;
  const shown: [string, ReactNode][] = [
    [rows.name, proposal.name],
    [rows.role, proposal.public_role],
    [rows.page, <SourceLink key="page" url={proposal.source_url} />],
  ];
  if (proposal.wikidata_qid !== null) {
    shown.push([
      rows.qid,
      <a key="qid" href={wikidataUrl(proposal.wikidata_qid)} rel={EXTERNAL} className={link}>
        {proposal.wikidata_qid}
      </a>,
    ]);
  }
  if (item.known !== null) {
    shown.push([
      texts.knownOnSite,
      <Link key="known" href={`/personne/${item.known.id}`} className={link}>
        {item.known.name}
      </Link>,
    ]);
  }
  return <Rows rows={shown} />;
}

/** One choice among a few, as radio buttons under a legend. */
function Choice<T extends string>({
  legend,
  hint,
  options,
  chosen,
  onChoose,
}: {
  legend: string;
  hint?: string;
  options: readonly (readonly [T, string])[];
  chosen: T | null;
  onChoose: (value: T) => void;
}) {
  const id = useId();
  return (
    <fieldset className="flex flex-col gap-2" aria-describedby={hint ? `${id}-hint` : undefined}>
      <legend className="font-medium">{legend}</legend>
      {hint && (
        <p id={`${id}-hint`} className={muted}>
          {hint}
        </p>
      )}
      {options.map(([value, label]) => (
        <label key={value} className="flex items-start gap-2">
          <input
            type="radio"
            name={id}
            value={value}
            className="mt-1"
            checked={chosen === value}
            onChange={() => onChoose(value)}
          />
          <span>{label}</span>
        </label>
      ))}
    </fieldset>
  );
}

/** What Wikidata says of the item read: whether it can be accepted, its names, its parties. */
function Reading({
  read,
  name,
  kind,
  onName,
  onKind,
}: {
  read: PersonPreview;
  name: string | null;
  kind: PersonKind | null;
  onName: (name: string) => void;
  onKind: (kind: PersonKind) => void;
}) {
  if (!read.in_wikidata) {
    return (
      <Section title={texts.item}>
        <p role="note">{texts.notInWikidata}</p>
      </Section>
    );
  }
  const date = (value: string | null) => (value === null ? null : formatSpoken(value));
  return (
    <Section title={texts.item}>
      <p>
        <a href={wikidataUrl(read.wikidata_qid)} rel={EXTERNAL} className={link}>
          {texts.wikidataLink}
        </a>{" "}
        <span className={muted}>{read.wikidata_qid}</span>
      </p>
      {!read.human && <p role="note">{texts.notHuman}</p>}
      {read.human && read.names.length === 0 && <p role="note">{texts.noName}</p>}
      {read.known !== null && (
        <p role="note">
          {texts.knownOnSite}{" "}
          <Link href={`/personne/${read.known.id}`} className={link}>
            {read.known.name}
          </Link>
        </p>
      )}
      {acceptable(read) && (
        <Choice
          legend={texts.displayName}
          hint={texts.displayNameHint}
          options={read.names.map((each) => [each, each] as const)}
          chosen={name}
          onChoose={onName}
        />
      )}
      {read.aliases.length > 0 && (
        <div>
          <p className="font-medium">{texts.aliases}</p>
          <p className={`${muted} [overflow-wrap:anywhere]`}>{read.aliases.join(", ")}</p>
        </div>
      )}
      {read.an_actor_ref !== null && (
        <div>
          <p className="font-medium">{texts.reference(read.an_actor_ref)}</p>
          <p className={muted}>{texts.referenceHelp}</p>
          <p>
            <a href={assemblyUrl(read.an_actor_ref)} rel={EXTERNAL} className={link}>
              {texts.referencePage}
            </a>
          </p>
        </div>
      )}
      {read.reference_known !== null && (
        <p role="note">
          {texts.referenceKnown}{" "}
          <Link href={`/personne/${read.reference_known.id}`} className={link}>
            {read.reference_known.name}
          </Link>
        </p>
      )}
      {read.country_codes.length > 0 && (
        <p>
          <span className="font-medium">{texts.countries}</span>
          {fr.separator}
          {read.country_codes.join(", ")}
        </p>
      )}
      <div>
        <p className="font-medium">{fr.profile.affiliations}</p>
        {read.affiliations.length === 0 ? (
          <p className={muted}>{texts.noAffiliation}</p>
        ) : (
          <ul className="list-disc pl-6">
            {read.affiliations.map((each, index) => (
              <li key={`${each.org_wikidata_qid}-${each.start ?? ""}-${index}`}>
                {each.org_label}
                {fr.profile.period(date(each.start), date(each.end))}
              </li>
            ))}
          </ul>
        )}
      </div>
      {acceptable(read) && (
        <Choice
          legend={texts.kind}
          options={Object.entries(KINDS) as [PersonKind, string][]}
          chosen={kind}
          onChoose={onKind}
        />
      )}
    </Section>
  );
}

/** One proposed person, by the id of its contribution. */
export function ModerationPerson({ contributionId }: { contributionId: string }) {
  const id = useId();
  const inBrowser = useInBrowser();
  const [state, setState] = useState<State>({ kind: "loading" });
  const [round, setRound] = useState(0);
  const [qid, setQid] = useState<string | null>(null);
  const [read, setRead] = useState<PersonPreview | null>(null);
  const [reading, setReading] = useState(false);
  const [name, setName] = useState<string | null>(null);
  const [kind, setKind] = useState<PersonKind | null>(null);
  const [facts, setFacts] = useState("");
  const [ground, setGround] = useState("");
  const [sending, setSending] = useState<"accept" | "reject" | null>(null);
  const [error, setError] = useState<Failure | null>(null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [stale, setStale] = useState(false);
  // Which reading of the item is the current one: a change of the field, or a reload, makes any
  // reading still on its way an old one, dropped when it comes back.
  const readings = useRef(0);

  // Run again when the page is shown again (Next keeps it, hidden, cacheComponents), or read
  // again after a decision: what Wikidata said is read again before any acceptance.
  useEffect(() => {
    const controller = new AbortController();
    getProposedPerson(contributionId, controller.signal).then(
      (found) => {
        setState({ kind: "ready", item: found });
        setStale(false);
      },
      (caught: unknown) => {
        if (controller.signal.aborted) return;
        const next = moderationFailure(caught, texts.error);
        if (next.kind === "signed-out") setSession(null);
        const kept = next.kind === "failed" || next.kind === "missing";
        setState((current) =>
          kept && current.kind === "ready" && current.item.id === contributionId ? current : next,
        );
        setStale(kept);
      },
    );
    return () => {
      controller.abort();
      readings.current += 1;
      setRead(null);
    };
  }, [contributionId, round]);

  function forgetReading(): void {
    readings.current += 1;
    setRead(null);
    setName(null);
    setKind(null);
  }

  function reload(): void {
    forgetReading();
    setRound((current) => current + 1);
  }

  function refused(caught: unknown): void {
    if (!(caught instanceof ApiError)) {
      setError({ message: decision.failed, personId: null });
    } else if (caught.status === 401) {
      setSession(null);
      setState({ kind: "signed-out" });
    } else if (caught.status === 403) {
      setState({ kind: "forbidden" });
    } else if (caught.problem?.errors?.[0]?.type === ITEM_CHANGED) {
      forgetReading();
      setError({ message: texts.itemChanged, personId: null });
    } else if (caught.problem?.errors?.[0]?.type === REFERENCE_TAKEN) {
      setError({ message: texts.referenceTaken, personId: caught.existingId });
    } else if (caught.existingId !== null) {
      setError({ message: texts.knownOnSite, personId: caught.existingId });
    } else if (caught.status === 409 || caught.status === 404) {
      setOutcome({ kind: "conflict" });
      reload();
    } else if (caught.status === 422) {
      const code = caught.problem?.errors?.[0]?.type ?? "";
      setError({ message: isRefusal(code) ? REFUSALS[code] : texts.refused, personId: null });
    } else if (caught.status === 503) {
      setError({ message: texts.unreachable, personId: null });
    } else {
      setError({ message: decision.failed, personId: null });
    }
  }

  async function readItem(typed: string): Promise<void> {
    if (reading) return;
    setOutcome(null);
    const wanted = typed.trim().toUpperCase();
    if (!QID.test(wanted)) {
      setError({ message: texts.badQid, personId: null });
      return;
    }
    setQid(wanted);
    setReading(true);
    setError(null);
    const mine = ++readings.current;
    try {
      const found = await previewPerson(contributionId, wanted);
      if (mine !== readings.current) return;
      setRead(found);
      setKind(null);
      setName(
        state.kind === "ready" && found.names.includes(state.item.proposed_person.name)
          ? state.item.proposed_person.name
          : null,
      );
    } catch (caught) {
      if (mine !== readings.current) return;
      if (caught instanceof ApiError && [401, 403, 404, 409].includes(caught.status)) {
        refused(caught);
      } else if (caught instanceof ApiError && caught.status === 503) {
        setError({ message: texts.unreachable, personId: null });
      } else if (caught instanceof ApiError && caught.status === 422) {
        setError({ message: texts.badQid, personId: null });
      } else {
        setError({ message: texts.readFailed, personId: null });
      }
    } finally {
      setReading(false);
    }
  }

  async function decide(action: "accept" | "reject"): Promise<void> {
    if (sending !== null) return;
    setOutcome(null);
    if (facts.trim() === "" || ground.trim() === "") {
      setError({ message: decision.missingReasons, personId: null });
      return;
    }
    if (action === "accept" && (read === null || !acceptable(read))) return;
    if (action === "accept" && (name === null || kind === null)) {
      setError({ message: texts.missingChoice, personId: null });
      return;
    }
    setError(null);
    setSending(action);
    try {
      if (action === "accept" && read !== null && name !== null && kind !== null) {
        const decided = await acceptPerson(contributionId, {
          facts,
          ground,
          wikidata_qid: read.wikidata_qid,
          display_name: name,
          kind,
          an_actor_ref: read.an_actor_ref,
        });
        setOutcome({ kind: "accepted", personId: decided.person_id });
      } else {
        await rejectPerson(contributionId, { facts, ground });
        setOutcome({ kind: "rejected" });
      }
      setFacts("");
      setGround("");
      reload();
    } catch (caught) {
      refused(caught);
    } finally {
      setSending(null);
    }
  }

  if (!inBrowser) return <NoScript />;
  if (state.kind === "loading") return <p className={muted}>{texts.loading}</p>;
  if (state.kind !== "ready") return <ModerationRefused failure={state} missing={texts.notFound} />;

  const { item } = state;
  const waiting = item.status === "submitted";
  const typed = qid ?? item.proposed_person.wikidata_qid ?? "";
  const status = waiting ? fr.contribution.person.waiting : fr.contribution.statuses[item.status];
  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-col gap-1">
        <p role="status">
          <strong className="text-lg font-semibold">{status}</strong>
        </p>
        <p className={muted}>
          {decision.proposedBy(item.contributor_handle, formatDay(item.created_at))}
        </p>
        {item.account_deleted && <p className="font-medium">{moderation.queue.accountDeleted}</p>}
      </div>
      {stale && (
        <p role="alert" className="font-medium">
          {decision.reloadFailed}
        </p>
      )}
      {outcome !== null && (
        <div aria-live="polite" className="flex flex-col gap-1 font-medium">
          {outcome.kind === "accepted" && <p>{texts.accepted}</p>}
          {outcome.kind === "accepted" && outcome.personId !== null && (
            <p>
              <Link href={`/personne/${outcome.personId}`} className={link}>
                {texts.seePerson}
              </Link>
            </p>
          )}
          {outcome.kind === "rejected" && <p>{decision.rejected}</p>}
          {outcome.kind === "conflict" && <p>{decision.conflict}</p>}
        </div>
      )}
      <section aria-labelledby={`${id}-proposal`} className={`${panel} flex flex-col gap-3`}>
        <h2 id={`${id}-proposal`} className="text-xl font-semibold">
          {decision.proposal}
        </h2>
        <Proposal item={item} />
      </section>
      {item.appeal !== null && (
        <ContributorAppeal appeal={item.appeal} decisions={item.decisions} />
      )}
      <Decisions decisions={item.decisions} />
      {!waiting ? (
        <p className="font-medium">{decision.notWaiting}</p>
      ) : (
        <Section title={decision.decide}>
          {!item.account_deleted && (
            <div className="flex flex-col gap-2">
              <label htmlFor={`${id}-qid`} className="font-medium">
                {texts.qid}
              </label>
              <p id={`${id}-qid-hint`} className={muted}>
                {texts.qidHint} {texts.readHint}
              </p>
              <input
                id={`${id}-qid`}
                type="text"
                className={control}
                autoComplete="off"
                autoCapitalize="characters"
                spellCheck={false}
                maxLength={20}
                aria-describedby={`${id}-qid-hint`}
                value={typed}
                onChange={(event) => {
                  setQid(event.target.value);
                  forgetReading();
                }}
              />
              <div>
                <button
                  type="button"
                  className={quietButton}
                  aria-disabled={reading}
                  onClick={() => void readItem(typed)}
                >
                  {reading ? texts.reading : texts.read}
                </button>
              </div>
            </div>
          )}
          {read !== null && !item.account_deleted && (
            <Reading read={read} name={name} kind={kind} onName={setName} onKind={setKind} />
          )}
          <ReasonFields facts={facts} ground={ground} onFacts={setFacts} onGround={setGround} />
          {error !== null && (
            <p role="alert" className="font-medium">
              {error.message}
              {error.personId !== null && (
                <>
                  {" "}
                  <Link href={`/personne/${error.personId}`} className={link}>
                    {texts.seePerson}
                  </Link>
                </>
              )}
            </p>
          )}
          <div className="flex flex-wrap gap-4">
            {read !== null && acceptable(read) && !item.account_deleted && (
              <button
                type="button"
                className={button}
                aria-disabled={sending !== null}
                onClick={() => void decide("accept")}
              >
                {sending === "accept" ? texts.accepting : texts.accept}
              </button>
            )}
            <button
              type="button"
              className={quietButton}
              aria-disabled={sending !== null}
              onClick={() => void decide("reject")}
            >
              {sending === "reject" ? decision.rejecting : decision.reject}
            </button>
          </div>
        </Section>
      )}
      <p>
        <Link href="/moderation" className={link}>
          {decision.back}
        </Link>
      </p>
    </div>
  );
}
