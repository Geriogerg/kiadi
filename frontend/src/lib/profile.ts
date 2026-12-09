// The filters of a profile live in its address (roadmap S14): a link or a plain form changes
// them, so the page works without JavaScript and a filtered view can be shared. French names
// in the address (`theme`, `du`, `au`, `curseur`); a value that cannot be one is dropped.

export interface ProfileFilters {
  theme: string | null;
  from: string | null;
  to: string | null;
  cursor: string | null;
}

export const NO_FILTERS: ProfileFilters = { theme: null, from: null, to: null, cursor: null };

type Query = Record<string, string | string[] | undefined>;

// The same shapes as the API (a theme slug, a whole day, an opaque cursor).
const THEME = /^[a-z0-9]+(-[a-z0-9]+)*$/;
const DAY = /^\d{4}-\d{2}-\d{2}$/;
const CURSOR = /^[A-Za-z0-9_-]+$/;

function one(value: string | string[] | undefined): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

function day(value: string | null): string | null {
  if (value === null || !DAY.test(value)) return null;
  const time = Date.parse(`${value}T00:00:00Z`);
  // `2026-02-30` parses as a day of March in some engines: keep only a day that reads back.
  return !Number.isNaN(time) && new Date(time).toISOString().slice(0, 10) === value ? value : null;
}

export function readFilters(query: Query): ProfileFilters {
  const theme = one(query.theme);
  const cursor = one(query.curseur);
  let from = day(one(query.du));
  let to = day(one(query.au));
  if (from !== null && to !== null && from > to) {
    from = null;
    to = null;
  }
  return {
    theme: theme !== null && theme.length <= 40 && THEME.test(theme) ? theme : null,
    from,
    to,
    cursor: cursor !== null && cursor.length <= 200 && CURSOR.test(cursor) ? cursor : null,
  };
}

/** The address of a profile with these filters. */
export function profileHref(personId: string, filters: ProfileFilters = NO_FILTERS): string {
  const params = new URLSearchParams();
  if (filters.theme) params.set("theme", filters.theme);
  if (filters.from) params.set("du", filters.from);
  if (filters.to) params.set("au", filters.to);
  if (filters.cursor) params.set("curseur", filters.cursor);
  const path = `/personne/${encodeURIComponent(personId)}`;
  return params.size > 0 ? `${path}?${params}` : path;
}

/** Whether something narrows the timeline (the cursor only says where a page starts). */
export function isFiltered(filters: ProfileFilters): boolean {
  return filters.theme !== null || filters.from !== null || filters.to !== null;
}
