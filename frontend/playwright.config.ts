import { defineConfig, devices } from "@playwright/test";

// End-to-end tests of the web app (roadmap S12): the built app in a real browser, against a
// whole API with a real PostgreSQL and fake models (backend/tests/e2e_server.py). Needs Docker
// (the database is a container) and `pnpm exec playwright install chromium`.
// Ports of their own, so that a running `make api` or `make web` is left alone.
const API_URL = "http://127.0.0.1:8010";
const WEB_URL = "http://127.0.0.1:3010";
const ci = Boolean(process.env.CI);

export default defineConfig({
  testDir: "tests/e2e",
  // One API and one database for every test: a search made by a test stays readable by the
  // next, and the order of the tests is the order of the file.
  workers: 1,
  fullyParallel: false,
  forbidOnly: ci,
  retries: ci ? 1 : 0,
  reporter: ci ? "github" : "list",
  use: {
    baseURL: WEB_URL,
    locale: "fr-FR",
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: `uv run --directory ../backend python tests/e2e_server.py --port 8010 --origin ${WEB_URL}`,
      url: `${API_URL}/healthz`,
      timeout: 240_000,
      reuseExistingServer: !ci,
    },
    {
      // The app as the Docker image serves it (frontend/Dockerfile): the standalone server
      // with its static files beside it. The address of the API for the browser is fixed when
      // the app is built (NEXT_PUBLIC_API_URL).
      command:
        "pnpm build && mkdir -p .next/standalone/.next/static" +
        " && cp -R .next/static/. .next/standalone/.next/static/" +
        " && node .next/standalone/server.js",
      env: {
        NEXT_PUBLIC_API_URL: API_URL,
        // The server renders the profile of a person itself: where it reaches the API.
        API_INTERNAL_URL: API_URL,
        // Who publishes the site, written into the legal pages when the app is built: a
        // fictional name. The other values stay unset, so the pages say what is missing.
        SITE_PUBLISHER: "Association Exemple (jeu de test)",
        SITE_PUBLICATION_DIRECTOR: "",
        SITE_HOST: "",
        SITE_CONTACT_EMAIL: "",
        NEXT_TELEMETRY_DISABLED: "1",
        PORT: "3010",
        HOSTNAME: "127.0.0.1",
      },
      url: WEB_URL,
      timeout: 240_000,
      reuseExistingServer: !ci,
    },
  ],
});
