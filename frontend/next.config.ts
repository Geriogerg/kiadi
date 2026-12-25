import type { NextConfig } from "next";
import { API_URL } from "./src/lib/config";
import { securityHeaders } from "./src/lib/security-headers";

const nextConfig: NextConfig = {
  // Self-contained server bundle (.next/standalone) used by the Docker image.
  output: "standalone",
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  // The search is the home page since S36: a link to its former page still works, with the person
  // it names (`?personne=`). A result keeps its address (/recherche/<id>).
  async redirects() {
    return [{ source: "/recherche", destination: "/", permanent: false }];
  },
  // The security headers of every page and file (roadmap S16, ADR-0028). Fixed when the app is
  // built, like the address of the API the policy lets the browser call.
  async headers() {
    return [
      {
        source: "/(.*)",
        headers: securityHeaders({
          apiUrl: API_URL,
          development: process.env.NODE_ENV === "development",
        }),
      },
    ];
  },
};

export default nextConfig;
