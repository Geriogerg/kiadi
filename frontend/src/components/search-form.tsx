"use client";

import { useRouter } from "next/navigation";
import {
  useEffect,
  useId,
  useLayoutEffect,
  useState,
  useSyncExternalStore,
  type FormEvent,
} from "react";
import { fr } from "@/i18n/fr";
import { ApiError, getPerson, searchClaim, type PersonCard } from "@/lib/paroles";
import { PersonCombobox } from "@/components/person-combobox";
import { button, control, muted, panel, quietButton } from "@/components/styles";

// The bounds of a hypothesis in the API (PAROLES_HYPOTHESIS_MAX_CHARS); the API has the last word.
const HYPOTHESIS_MIN_CHARS = 3;
const HYPOTHESIS_MAX_CHARS = 300;

type Field = "person" | "hypothesis" | null;

function refusal(error: unknown): string {
  if (!(error instanceof ApiError)) return fr.search.errors.network;
  if (error.status === 429) {
    return fr.search.errors.rateLimited(Math.ceil((error.retryAfterS ?? 60) / 60));
  }
  if (error.status === 404) return fr.search.errors.personGone;
  if (error.status === 422) return fr.search.errors.invalid;
  if (error.status === 503) return fr.search.errors.unavailable;
  return fr.search.errors.network;
}

function nothingToWatch(): () => void {
  return () => undefined;
}

/**
 * `false` in the page the server sends, `true` once the script of the form runs in the browser.
 * The page is sent built: until then, what is typed shows in a field the form does not read.
 */
function useInBrowser(): boolean {
  return useSyncExternalStore(
    nothingToWatch,
    () => true,
    () => false,
  );
}

/** Choose a person, write a hypothesis, search: the result page of the search opens. */
export function SearchForm() {
  const router = useRouter();
  const id = useId();
  const [person, setPerson] = useState<PersonCard | null>(null);
  const [hypothesis, setHypothesis] = useState("");
  const [includeUnverifiable, setIncludeUnverifiable] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<{ field: Field; message: string } | null>(null);
  // The person a profile sent here (`?personne=<id>`), once the API has confirmed them.
  const [preselected, setPreselected] = useState<string | null>(null);
  const inBrowser = useInBrowser();

  useEffect(() => {
    // Read from the address once the page is in the browser: the page itself stays static.
    const personId = new URLSearchParams(window.location.search).get("personne");
    if (!personId) return;
    const controller = new AbortController();
    getPerson(personId, controller.signal).then(
      (found) => {
        setPerson((current) => current ?? found);
        setPreselected(found.id);
      },
      () => undefined, // unknown or unreachable: the field stays empty, as without the link
    );
    return () => controller.abort();
  }, []);

  // Next keeps this page, hidden, while the result is read, and shows it again as it was left:
  // busy. Leaving it ends the sending, so the form is ready when the reader comes back.
  useLayoutEffect(() => () => setSubmitting(false), []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (submitting) return;
    const text = hypothesis.trim();
    if (person === null) {
      setError({ field: "person", message: fr.search.errors.person });
      return;
    }
    if (text.length < HYPOTHESIS_MIN_CHARS || text.length > HYPOTHESIS_MAX_CHARS) {
      setError({
        field: "hypothesis",
        message: fr.search.errors.hypothesis(HYPOTHESIS_MIN_CHARS, HYPOTHESIS_MAX_CHARS),
      });
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const search = await searchClaim(person.id, text, { includeUnverifiable });
      router.push(`/recherche/${search.query_id}`);
    } catch (caught) {
      setError({ field: null, message: refusal(caught) });
      setSubmitting(false);
    }
  }

  const errorId = `${id}-error`;
  const describes = (field: Field, hintId: string) =>
    error?.field === field ? `${hintId} ${errorId}` : hintId;
  return (
    <form onSubmit={submit} noValidate className={`${panel} sm:p-6`}>
      {/* Disabled until the form reads its fields: nothing typed is lost. */}
      <fieldset disabled={!inBrowser} className="flex min-w-0 flex-col gap-6">
        <div className="flex flex-col gap-1">
          <label htmlFor={`${id}-person`} className="font-medium">
            {fr.search.personLabel}
          </label>
          <p id={`${id}-person-hint`} className={muted}>
            {fr.search.personHint}
          </p>
          <PersonCombobox
            // The field shows the name it starts with: start it again when that person arrives.
            key={preselected ?? "none"}
            inputId={`${id}-person`}
            value={person}
            onChange={setPerson}
            describedBy={describes("person", `${id}-person-hint`)}
            invalid={error?.field === "person"}
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor={`${id}-hypothesis`} className="font-medium">
            {fr.search.hypothesisLabel}
          </label>
          <p id={`${id}-hypothesis-hint`} className={muted}>
            {fr.search.hypothesisHint(HYPOTHESIS_MIN_CHARS, HYPOTHESIS_MAX_CHARS)}
          </p>
          <textarea
            id={`${id}-hypothesis`}
            className={`${control} font-serif text-lg`}
            rows={2}
            maxLength={HYPOTHESIS_MAX_CHARS}
            aria-describedby={describes("hypothesis", `${id}-hypothesis-hint`)}
            aria-invalid={error?.field === "hypothesis" || undefined}
            value={hypothesis}
            onChange={(event) => setHypothesis(event.target.value)}
          />
          <p className={muted}>
            {fr.search.hypothesisCount(hypothesis.length, HYPOTHESIS_MAX_CHARS)}
          </p>
        </div>
        <div className="flex flex-col gap-1">
          <label className="flex items-start gap-2">
            <input
              type="checkbox"
              className="mt-1"
              aria-describedby={`${id}-unverifiable-hint`}
              checked={includeUnverifiable}
              onChange={(event) => setIncludeUnverifiable(event.target.checked)}
            />
            {fr.search.includeUnverifiable}
          </label>
          <p id={`${id}-unverifiable-hint`} className={muted}>
            {fr.search.includeUnverifiableHint}
          </p>
        </div>
        {error !== null && (
          <p id={errorId} role="alert" className="font-medium">
            {error.message}
          </p>
        )}
        <div>
          <button type="submit" className={button} aria-disabled={submitting}>
            {submitting ? fr.search.submitting : fr.search.submit}
          </button>
        </div>
        <div role="group" aria-labelledby={`${id}-examples`} className="flex flex-col gap-2">
          <p id={`${id}-examples`} className={muted}>
            {fr.search.examplesLabel}
          </p>
          <div className="flex flex-wrap gap-2">
            {fr.search.examples.map((example) => (
              <button
                key={example}
                type="button"
                className={`${quietButton} text-left`}
                onClick={() => setHypothesis(example)}
              >
                {example}
              </button>
            ))}
          </div>
        </div>
      </fieldset>
    </form>
  );
}
