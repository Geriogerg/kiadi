// Where the API lives, as the browser reaches it (roadmap S12). The value is fixed when the
// app is built (NEXT_PUBLIC_ variables are inlined by `next build`): an empty value means the
// same origin as the pages (production, behind the reverse proxy); unset, the local API of
// `make api`.
export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000").replace(
  /\/+$/,
  "",
);

/**
 * Where the Next server reaches the API when it renders a page itself (the profile of a
 * person): `API_INTERNAL_URL`, read when the server runs (in a container network the API is
 * not at the address the browser uses), else the address of the browser.
 */
export function serverApiUrl(): string {
  const internal = process.env.API_INTERNAL_URL;
  return internal ? internal.replace(/\/+$/, "") : API_URL;
}
