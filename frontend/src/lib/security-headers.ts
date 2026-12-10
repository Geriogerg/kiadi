// The security headers of every page (roadmap S16, ADR-0028), set by next.config.ts when the
// app is built. Strict-Transport-Security is not among them: the reverse proxy sends it, which
// alone knows the site is served in https (deploy/security.caddy).

type Options = {
  /** Where the browser reaches the API (NEXT_PUBLIC_API_URL); empty: the origin of the pages. */
  apiUrl: string;
  /** `next dev`: its tools evaluate scripts and write their own styles in the page. */
  development: boolean;
};

function origin(url: string): string | null {
  try {
    return new URL(url).origin;
  } catch {
    return null; // empty or relative: the origin of the pages
  }
}

/**
 * Everything comes from the site itself; the browser may also call the API when it lives at
 * another origin. Scripts written in the page are allowed ('unsafe-inline'): Next writes the
 * data of a page in such scripts, and the alternative, a nonce, would make every page be
 * rendered again at each visit.
 */
export function contentSecurityPolicy({ apiUrl, development }: Options): string {
  const api = origin(apiUrl);
  return [
    "default-src 'self'",
    `script-src 'self' 'unsafe-inline'${development ? " 'unsafe-eval'" : ""}`,
    `style-src 'self'${development ? " 'unsafe-inline'" : ""}`,
    "img-src 'self' data:",
    "font-src 'self'",
    `connect-src 'self'${api ? ` ${api}` : ""}`,
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}

export function securityHeaders(options: Options): { key: string; value: string }[] {
  return [
    { key: "Content-Security-Policy", value: contentSecurityPolicy(options) },
    { key: "X-Content-Type-Options", value: "nosniff" },
    // For browsers that do not read frame-ancestors.
    { key: "X-Frame-Options", value: "DENY" },
    { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
    { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
    {
      key: "Permissions-Policy",
      value: "camera=(), microphone=(), geolocation=(), payment=(), usb=(), browsing-topics=()",
    },
  ];
}
