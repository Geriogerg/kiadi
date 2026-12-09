"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { fr } from "@/i18n/fr";
import { searchPersons, type PersonCard } from "@/lib/paroles";
import { control, muted } from "@/components/styles";

// The API refuses a shorter query.
const QUERY_MIN_CHARS = 2;

type Status = "idle" | "loading" | "error";

function optionText(person: PersonCard): string {
  return person.party === null
    ? person.display_name
    : fr.search.personOption(person.display_name, person.party.label);
}

/**
 * Choose a person by typing their name: an editable combobox with a list of suggestions
 * (WAI-ARIA combobox pattern, list autocomplete). The list comes from the API as the name is
 * typed; only a person chosen in the list is a value.
 */
export function PersonCombobox({
  inputId,
  value,
  onChange,
  describedBy,
  invalid = false,
  delayMs = 200,
}: {
  inputId: string;
  value: PersonCard | null;
  onChange: (person: PersonCard | null) => void;
  describedBy?: string;
  invalid?: boolean;
  /** How long typing must pause before the API is asked. */
  delayMs?: number;
}) {
  const listId = useId();
  const statusId = useId();
  const [text, setText] = useState(value?.display_name ?? "");
  const [options, setOptions] = useState<PersonCard[] | null>(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [status, setStatus] = useState<Status>("idle");
  const latest = useRef(0);

  const query = text.trim().replace(/\s+/g, " ");
  const searching = value === null && query.length >= QUERY_MIN_CHARS;

  useEffect(() => {
    if (!searching) return;
    const request = ++latest.current;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      setStatus("loading");
      try {
        const found = await searchPersons(query, controller.signal);
        if (request !== latest.current) return; // a newer query was typed meanwhile
        setOptions(found);
        setOpen(true);
        setActive(-1);
        setStatus("idle");
      } catch {
        if (request !== latest.current || controller.signal.aborted) return;
        setOptions(null);
        setStatus("error");
      }
    }, delayMs);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [searching, query, delayMs]);

  function typed(next: string) {
    setText(next);
    if (value !== null) onChange(null); // the text is no longer the person chosen
    if (next.trim().replace(/\s+/g, " ").length < QUERY_MIN_CHARS) {
      latest.current += 1; // an answer still on its way is for a query no longer shown
      setOptions(null);
      setOpen(false);
      setActive(-1);
      setStatus("idle");
    }
  }

  function choose(person: PersonCard) {
    latest.current += 1;
    setText(person.display_name);
    setOptions(null);
    setOpen(false);
    setActive(-1);
    setStatus("idle");
    onChange(person);
  }

  const listed = open && options !== null && options.length > 0 ? options : null;

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape") {
      setOpen(false);
      setActive(-1);
      return;
    }
    if (event.key === "ArrowDown" && listed === null && options !== null && options.length > 0) {
      event.preventDefault();
      setOpen(true);
      setActive(0);
      return;
    }
    if (listed === null) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((active + 1) % listed.length);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((active - 1 + listed.length) % listed.length);
    } else if (event.key === "Enter" && active >= 0) {
      event.preventDefault(); // choose the person; do not send the form
      const person = listed[active];
      if (person !== undefined) choose(person);
    }
  }

  let message = "";
  if (status === "loading") message = fr.search.personLoading;
  else if (status === "error") message = fr.search.personError;
  else if (options !== null) {
    message = options.length === 0 ? fr.search.personNone : fr.search.personCount(options.length);
  }

  return (
    <div className="relative">
      <input
        id={inputId}
        type="text"
        role="combobox"
        className={control}
        autoComplete="off"
        spellCheck={false}
        placeholder={fr.search.personPlaceholder}
        aria-autocomplete="list"
        aria-expanded={listed !== null}
        aria-controls={listed !== null ? listId : undefined}
        aria-activedescendant={listed !== null && active >= 0 ? `${listId}-${active}` : undefined}
        aria-describedby={describedBy === undefined ? statusId : `${describedBy} ${statusId}`}
        aria-invalid={invalid || undefined}
        value={text}
        onChange={(event) => typed(event.target.value)}
        onKeyDown={onKeyDown}
        onBlur={() => setOpen(false)}
      />
      {listed !== null && (
        <ul
          id={listId}
          role="listbox"
          aria-label={fr.search.personLabel}
          className="absolute z-10 mt-1 max-h-72 w-full list-none overflow-auto rounded-md border border-control bg-background shadow-lg"
        >
          {listed.map((person, index) => (
            <li
              key={person.id}
              id={`${listId}-${index}`}
              role="option"
              aria-selected={index === active}
              className={`cursor-pointer px-3 py-2 ${index === active ? "bg-surface font-medium" : ""}`}
              // Keep the focus in the field: the click must not close the list first.
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => choose(person)}
            >
              {optionText(person)}
            </li>
          ))}
        </ul>
      )}
      <p id={statusId} role="status" className={`mt-1 min-h-5 ${muted}`}>
        {message}
      </p>
    </div>
  );
}
