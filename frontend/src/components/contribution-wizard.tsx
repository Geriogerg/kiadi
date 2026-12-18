"use client";

// "Contribuer" (roadmap S24, ADR-0033): a statement proposed in three steps, its source, its
// words, its person, then sent. The checks made here only spare a round trip: the API has the
// last word, and its refusal is said in French at the field it names, back on its step.
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { fr } from "@/i18n/fr";
import {
  formatMoment,
  isSpokenDate,
  isTweetAddress,
  parseMoment,
  refusalOf,
} from "@/lib/contributions";
import { formatSpoken } from "@/lib/format";
import {
  acceptTerms,
  ApiError,
  submitContribution,
  type PersonCard,
  type SourceKind,
  type StatementProposal,
} from "@/lib/paroles";
import { refreshSession, setSession, useSession } from "@/lib/session";
import { focusControl, NoScript, useInBrowser } from "@/components/intake";
import { PersonCombobox } from "@/components/person-combobox";
import { button, control, link, muted, panel, quietButton } from "@/components/styles";

const { wizard } = fr.contribution;
// Every kind of source of the contract has its name: a missing one fails the build.
const KINDS: Record<SourceKind, string> = fr.passage.sourceKinds;
const LANGUAGES = wizard.languages;
type Language = keyof typeof LANGUAGES;
const MEDIA: ReadonlySet<SourceKind> = new Set(["audio", "video"]);
const STEPS = ["source", "words", "person"] as const;
type Step = 0 | 1 | 2;

type Field = "url" | "kind" | "text" | "language" | "date" | "start" | "end" | "person" | "terms";
const STEP_OF: Record<Field, Step> = {
  url: 0,
  kind: 0,
  text: 1,
  language: 1,
  date: 1,
  start: 1,
  end: 1,
  person: 2,
  terms: 2,
};
// The fields the API names (`source.url`), as the form shows them.
const FIELD_OF: Record<string, Field> = {
  source: "url",
  "source.url": "url",
  "source.kind": "kind",
  text: "text",
  language: "language",
  spoken_at: "date",
  timestamp: "start",
  "timestamp.start_ms": "start",
  "timestamp.end_ms": "end",
  person_id: "person",
};

function isLanguage(value: string): value is Language {
  return Object.hasOwn(LANGUAGES, value);
}

function limitedFor(error: ApiError): string {
  return wizard.errors.limited(Math.ceil((error.retryAfterS ?? 60) / 60));
}

function SignedOut() {
  return (
    <div className="flex flex-col gap-4">
      <p>{wizard.signedOut}</p>
      <p className="flex flex-wrap gap-4">
        <Link href="/connexion" className={link}>
          {fr.account.nav.signIn}
        </Link>
        <Link href="/inscription" className={link}>
          {wizard.signUp}
        </Link>
      </p>
    </div>
  );
}

/** The form, once the reader is known to be signed in. */
function Wizard({ termsVersion }: { termsVersion: string }) {
  const id = useId();
  const router = useRouter();
  const [step, setStep] = useState<Step>(0);
  const [url, setUrl] = useState("");
  const [chosenKind, setChosenKind] = useState<SourceKind | null>(null);
  const [text, setText] = useState("");
  const [language, setLanguage] = useState<Language>("fr");
  const [date, setDate] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [person, setPerson] = useState<PersonCard | null>(null);
  const [needTerms, setNeedTerms] = useState(false);
  const [accepted, setAccepted] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<{ field: Field | null; message: string } | null>(null);
  // What takes the keyboard once the step shown has changed: its title, or a refused field.
  const focusNext = useRef<string | null>(null);

  const tweet = isTweetAddress(url);
  const kind: SourceKind | null = tweet ? "social_post" : chosenKind;
  const media = kind !== null && MEDIA.has(kind);
  const controls: Record<Field, string> = {
    url: `${id}-url`,
    kind: `${id}-kind`,
    text: `${id}-text`,
    language: `${id}-language`,
    date: `${id}-date`,
    start: `${id}-start`,
    end: `${id}-end`,
    person: `${id}-person`,
    terms: `${id}-terms`,
  };
  const titleId = `${id}-title`;
  const errorId = `${id}-error`;

  useEffect(() => {
    if (focusNext.current === null) return;
    focusControl(focusNext.current);
    focusNext.current = null;
  });

  function refuse(field: Field | null, message: string): void {
    setError({ field, message });
    if (field !== null) {
      setStep(STEP_OF[field]);
      focusNext.current = controls[field];
    }
  }

  function goTo(next: Step): void {
    setError(null);
    setStep(next);
    focusNext.current = titleId;
  }

  /** The first thing a step lacks, said at its field; null when it may be left. */
  function lacking(at: Step): { field: Field; message: string } | null {
    if (at === 0) {
      if (url.trim() === "") return { field: "url", message: wizard.errors.url };
      if (kind === null) return { field: "kind", message: wizard.errors.kind };
    }
    if (at === 1) {
      if (text.trim() === "") return { field: "text", message: wizard.errors.text };
      if (media && parseMoment(start) === null) {
        return { field: "start", message: wizard.errors.moment };
      }
      if (media && parseMoment(end) === null) {
        return { field: "end", message: wizard.errors.moment };
      }
      if (!tweet && date.trim() !== "" && !isSpokenDate(date)) {
        return { field: "date", message: wizard.errors.date };
      }
    }
    if (at === 2 && person === null) return { field: "person", message: wizard.errors.person };
    return null;
  }

  function proposal(personId: string, sourceKind: SourceKind): StatementProposal {
    const startMs = parseMoment(start);
    const endMs = parseMoment(end);
    return {
      kind: "add_statement",
      version: 1,
      person_id: personId,
      text: text.trim(),
      language,
      spoken_at: tweet || date.trim() === "" ? null : date.trim(),
      source: { url: url.trim(), kind: sourceKind },
      timestamp:
        MEDIA.has(sourceKind) && startMs !== null && endMs !== null
          ? { start_ms: startMs, end_ms: endMs }
          : null,
    };
  }

  function failed(caught: unknown): void {
    const refused = refusalOf(caught);
    if (refused !== null) {
      refuse(FIELD_OF[refused.field] ?? null, refused.message);
      return;
    }
    if (!(caught instanceof ApiError)) {
      refuse(null, wizard.errors.other);
    } else if (caught.status === 401) {
      setSession(null);
    } else if (caught.status === 409 && caught.conflictField === "terms_version") {
      setNeedTerms(true);
      setError(null);
      focusNext.current = `${id}-terms-title`;
    } else if (caught.status === 429) {
      refuse(null, limitedFor(caught));
    } else if (caught.status === 503) {
      refuse(null, wizard.errors.unavailable);
    } else {
      refuse(null, wizard.errors.other);
    }
  }

  async function send(): Promise<void> {
    if (person === null || kind === null) return;
    if (needTerms && !accepted) {
      refuse("terms", wizard.terms.required);
      return;
    }
    setSending(true);
    setError(null);
    try {
      if (needTerms) {
        try {
          await acceptTerms(termsVersion);
        } catch (caught) {
          if (caught instanceof ApiError && caught.status === 409) {
            refuse("terms", wizard.terms.stale);
            return;
          }
          throw caught;
        }
        setNeedTerms(false);
      }
      const stored = await submitContribution(proposal(person.id, kind));
      router.push(`/compte/contributions/${stored.id}`);
    } catch (caught) {
      failed(caught);
    } finally {
      setSending(false);
    }
  }

  function submit(event: FormEvent): void {
    event.preventDefault();
    if (sending) return;
    // Every step up to this one: a field emptied meanwhile is said at its place.
    for (let at = 0 as Step; at <= step; at = (at + 1) as Step) {
      const missing = lacking(at);
      if (missing !== null) {
        refuse(missing.field, missing.message);
        return;
      }
    }
    if (step < 2) {
      goTo((step + 1) as Step);
      return;
    }
    void send();
  }

  // A field's own error is read with it; another error is said under the step.
  const errorOn = (field: Field) => error?.field === field;
  const withError = (field: Field, hint: string) =>
    errorOn(field) ? `${hint} ${errorId}` : hint;
  const describes = (field: Field, hint?: string) =>
    hint === undefined ? (errorOn(field) ? errorId : undefined) : withError(field, hint);
  const fieldError = (field: Field) =>
    errorOn(field) && (
      <p id={errorId} role="alert" className="font-medium">
        {error?.message}
      </p>
    );
  const stepName = STEPS[step];

  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-6">
      <div className="flex flex-col gap-1">
        <p className={muted}>{wizard.stepCount(step + 1, STEPS.length)}</p>
        <h2 id={titleId} tabIndex={-1} className="text-xl font-semibold">
          {wizard.steps[stepName]}
        </h2>
      </div>

      {step === 0 && (
        <>
          <div className="flex flex-col gap-1">
            <label htmlFor={controls.url} className="font-medium">
              {wizard.urlLabel}
            </label>
            <p id={`${id}-url-hint`} className={muted}>
              {wizard.urlHint}
            </p>
            <input
              id={controls.url}
              type="url"
              inputMode="url"
              autoComplete="off"
              spellCheck={false}
              className={control}
              aria-describedby={describes("url", `${id}-url-hint`)}
              aria-invalid={errorOn("url") || undefined}
              value={url}
              onChange={(event) => setUrl(event.target.value)}
            />
            {fieldError("url")}
          </div>
          {tweet ? (
            <p>{wizard.tweet}</p>
          ) : (
            <div className="flex flex-col gap-1">
              <label htmlFor={controls.kind} className="font-medium">
                {wizard.kindLabel}
              </label>
              <select
                id={controls.kind}
                className={control}
                aria-describedby={describes("kind")}
                aria-invalid={errorOn("kind") || undefined}
                value={chosenKind ?? ""}
                onChange={(event) => setChosenKind((event.target.value as SourceKind) || null)}
              >
                <option value="">{wizard.kindChoose}</option>
                {(Object.keys(KINDS) as SourceKind[]).map((item) => (
                  <option key={item} value={item}>
                    {KINDS[item]}
                  </option>
                ))}
              </select>
              {fieldError("kind")}
            </div>
          )}
        </>
      )}

      {step === 1 && (
        <>
          <div className="flex flex-col gap-1">
            <label htmlFor={controls.text} className="font-medium">
              {wizard.textLabel}
            </label>
            <p id={`${id}-text-hint`} className={muted}>
              {wizard.textHint}
            </p>
            <textarea
              id={controls.text}
              rows={6}
              className={control}
              aria-describedby={describes("text", `${id}-text-hint`)}
              aria-invalid={errorOn("text") || undefined}
              value={text}
              onChange={(event) => setText(event.target.value)}
            />
            {fieldError("text")}
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor={controls.language} className="font-medium">
              {wizard.languageLabel}
            </label>
            <select
              id={controls.language}
              className={control}
              aria-describedby={describes("language")}
              aria-invalid={errorOn("language") || undefined}
              value={language}
              onChange={(event) => {
                if (isLanguage(event.target.value)) setLanguage(event.target.value);
              }}
            >
              {(Object.keys(LANGUAGES) as Language[]).map((code) => (
                <option key={code} value={code}>
                  {LANGUAGES[code]}
                </option>
              ))}
            </select>
            {fieldError("language")}
          </div>
          {media && (
            <fieldset className="flex flex-col gap-2" aria-describedby={`${id}-moment-hint`}>
              <p id={`${id}-moment-hint`} className={muted}>
                {wizard.momentHint}
              </p>
              <div className="flex flex-wrap gap-4">
                {(["start", "end"] as const).map((bound) => (
                  <div key={bound} className="flex flex-col gap-1">
                    <label htmlFor={controls[bound]} className="font-medium">
                      {bound === "start" ? wizard.startLabel : wizard.endLabel}
                    </label>
                    <input
                      id={controls[bound]}
                      type="text"
                      inputMode="numeric"
                      autoComplete="off"
                      className={`${control} w-32`}
                      aria-describedby={describes(bound, `${id}-moment-hint`)}
                      aria-invalid={errorOn(bound) || undefined}
                      value={bound === "start" ? start : end}
                      onChange={(event) =>
                        (bound === "start" ? setStart : setEnd)(event.target.value)
                      }
                    />
                  </div>
                ))}
              </div>
              {fieldError("start")}
              {fieldError("end")}
            </fieldset>
          )}
          {!tweet && (
            <div className="flex flex-col gap-1">
              <label htmlFor={controls.date} className="font-medium">
                {wizard.dateLabel}
              </label>
              <p id={`${id}-date-hint`} className={muted}>
                {wizard.dateHint}
              </p>
              <input
                id={controls.date}
                type="text"
                inputMode="numeric"
                autoComplete="off"
                className={`${control} w-48`}
                aria-describedby={describes("date", `${id}-date-hint`)}
                aria-invalid={errorOn("date") || undefined}
                value={date}
                onChange={(event) => setDate(event.target.value)}
              />
              {fieldError("date")}
            </div>
          )}
        </>
      )}

      {step === 2 && (
        <>
          <div className="flex flex-col gap-1">
            <label htmlFor={controls.person} className="font-medium">
              {wizard.personLabel}
            </label>
            <p id={`${id}-person-hint`} className={muted}>
              {wizard.personHint}
            </p>
            <PersonCombobox
              inputId={controls.person}
              value={person}
              onChange={setPerson}
              describedBy={withError("person", `${id}-person-hint`)}
              invalid={errorOn("person")}
            />
            {fieldError("person")}
            <p>
              <Link href="/contribuer/personne" className={link}>
                {wizard.proposePerson}
              </Link>
            </p>
          </div>
          <Summary
            url={url.trim()}
            kind={tweet ? wizard.tweetKind : kind === null ? "" : KINDS[kind]}
            text={text.trim()}
            language={LANGUAGES[language]}
            date={tweet ? null : date.trim() === "" ? wizard.noDate : formatSpoken(date.trim())}
            moment={
              media
                ? wizard.momentRange(
                    formatMoment(parseMoment(start) ?? 0),
                    formatMoment(parseMoment(end) ?? 0),
                  )
                : null
            }
            person={person?.display_name ?? wizard.noPerson}
          />
          {needTerms && (
            <section
              aria-labelledby={`${id}-terms-title`}
              className={`${panel} flex flex-col gap-3`}
            >
              <h3 id={`${id}-terms-title`} tabIndex={-1} className="font-semibold">
                {wizard.terms.title}
              </h3>
              <p>{wizard.terms.explanation}</p>
              <p>
                <Link href="/cgu#contribuer" className={link} target="_blank">
                  {wizard.terms.read}
                </Link>
              </p>
              <label className="flex items-start gap-2">
                <input
                  id={controls.terms}
                  type="checkbox"
                  className="mt-1"
                  aria-describedby={describes("terms")}
                  aria-invalid={errorOn("terms") || undefined}
                  checked={accepted}
                  onChange={(event) => setAccepted(event.target.checked)}
                />
                {wizard.terms.accept}
              </label>
              {fieldError("terms")}
            </section>
          )}
        </>
      )}

      {error !== null && error.field === null && (
        <p id={errorId} role="alert" className="font-medium">
          {error.message}
        </p>
      )}
      <div className="flex flex-wrap gap-4">
        {step > 0 && (
          <button type="button" className={quietButton} onClick={() => goTo((step - 1) as Step)}>
            {wizard.previous}
          </button>
        )}
        <button type="submit" className={button} aria-disabled={sending}>
          {step < 2 ? wizard.next : sending ? wizard.sending : wizard.submit}
        </button>
      </div>
    </form>
  );
}

function Summary(props: {
  url: string;
  kind: string;
  text: string;
  language: string;
  date: string | null;
  moment: string | null;
  person: string;
}) {
  const id = useId();
  const rows: [string, string][] = [
    [wizard.rows.source, props.url],
    [wizard.rows.kind, props.kind],
    [wizard.rows.text, props.text],
    [wizard.rows.language, props.language],
  ];
  if (props.date !== null) rows.push([wizard.rows.date, props.date]);
  if (props.moment !== null) rows.push([wizard.rows.moment, props.moment]);
  rows.push([wizard.rows.person, props.person]);
  return (
    <section aria-labelledby={`${id}-title`} className={`${panel} flex flex-col gap-3`}>
      <h3 id={`${id}-title`} className="font-semibold">
        {wizard.summary}
      </h3>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2">
        {rows.map(([term, value]) => (
          <div key={term} className="contents">
            <dt className="font-medium">{term}</dt>
            <dd className="[overflow-wrap:anywhere] whitespace-pre-line">{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

/**
 * Propose a statement. The reader must be signed in: the browser asks who they are, the page
 * itself is static. `termsVersion` is the version of the CGU of this build, accepted again here
 * when the API asks for it.
 */
export function ContributionWizard({ termsVersion }: { termsVersion: string }) {
  const inBrowser = useInBrowser();
  const session = useSession();
  const unknown = session.status === "unknown";
  useEffect(() => {
    if (unknown) void refreshSession();
  }, [unknown]);

  if (!inBrowser) return <NoScript />;
  if (session.status === "unknown") return <p className={muted}>{wizard.loading}</p>;
  if (session.status === "signed-out") return <SignedOut />;
  return <Wizard termsVersion={termsVersion} />;
}
