// @vitest-environment node
import { describe, expect, it } from "vitest";
import { contentSecurityPolicy, securityHeaders } from "@/lib/security-headers";

// The security headers of every page (roadmap S16, ADR-0028), set by next.config.ts.
function directives(policy: string): Record<string, string> {
  return Object.fromEntries(
    policy.split("; ").map((directive) => {
      const [name = "", ...sources] = directive.split(" ");
      return [name, sources.join(" ")];
    }),
  );
}

describe("the content security policy of the pages", () => {
  it("allows the API origin only when it is another origin", () => {
    const local = contentSecurityPolicy({ apiUrl: "http://127.0.0.1:8010", development: false });
    const behindTheProxy = contentSecurityPolicy({ apiUrl: "", development: false });
    const elsewhere = contentSecurityPolicy({
      apiUrl: "https://api.example.org/base/",
      development: false,
    });

    expect(directives(local)["connect-src"]).toBe("'self' http://127.0.0.1:8010");
    expect(directives(behindTheProxy)["connect-src"]).toBe("'self'");
    expect(directives(elsewhere)["connect-src"]).toBe("'self' https://api.example.org");
  });

  it("takes everything from the site itself, and nothing that frames or replaces it", () => {
    const policy = directives(contentSecurityPolicy({ apiUrl: "", development: false }));

    expect(policy).toMatchObject({
      "default-src": "'self'",
      "object-src": "'none'",
      "base-uri": "'self'",
      "form-action": "'self'",
      "frame-ancestors": "'none'",
    });
    // Next writes the data of a page in scripts of the page itself, and a nonce would make
    // every page be rendered again at each visit (ADR-0028).
    expect(policy["script-src"]).toBe("'self' 'unsafe-inline'");
  });

  // `next dev` evaluates scripts and writes the styles of its own tools in the page; the
  // built app does neither.
  it("lets the development tools of Next work, in development only", () => {
    const built = directives(contentSecurityPolicy({ apiUrl: "", development: false }));
    const development = directives(contentSecurityPolicy({ apiUrl: "", development: true }));

    expect(built["script-src"]).not.toContain("'unsafe-eval'");
    expect(built["style-src"]).toBe("'self'");
    expect(development["script-src"]).toContain("'unsafe-eval'");
    expect(development["style-src"]).toBe("'self' 'unsafe-inline'");
  });
});

describe("the security headers of the pages", () => {
  it("come with the policy, and forbid sniffing, framing and the sensors of the device", () => {
    const options = { apiUrl: "", development: false };
    const headers = Object.fromEntries(
      securityHeaders(options).map(({ key, value }) => [key, value]),
    );

    expect(headers).toMatchObject({
      "Content-Security-Policy": contentSecurityPolicy(options),
      "X-Content-Type-Options": "nosniff",
      "X-Frame-Options": "DENY",
      "Referrer-Policy": "strict-origin-when-cross-origin",
      "Cross-Origin-Opener-Policy": "same-origin",
    });
    expect(headers["Permissions-Policy"]).toContain("camera=()");
    expect(headers["Permissions-Policy"]).toContain("geolocation=()");
    // Told by the reverse proxy, which alone knows the site is served in https.
    expect(headers).not.toHaveProperty("Strict-Transport-Security");
  });
});
