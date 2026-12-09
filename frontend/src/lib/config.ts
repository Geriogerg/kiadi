// Where the API lives, as the browser reaches it (roadmap S12). The value is fixed when the
// app is built (NEXT_PUBLIC_ variables are inlined by `next build`): an empty value means the
// same origin as the pages (production, behind the reverse proxy); unset, the local API of
// `make api`.
export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000").replace(
  /\/+$/,
  "",
);
