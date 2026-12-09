import react from "@vitejs/plugin-react";
import tsconfigPaths from "vite-tsconfig-paths";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [tsconfigPaths(), react()],
  test: {
    environment: "jsdom",
    env: {
      // A fictional API: every request of a test is answered by the test itself.
      NEXT_PUBLIC_API_URL: "http://api.test",
      // Who publishes the site (legal pages) never comes from the shell of who runs the tests
      // (.env.example has these exported before a native build): a test sets what it needs.
      SITE_PUBLISHER: "",
      SITE_PUBLICATION_DIRECTOR: "",
      SITE_HOST: "",
      SITE_CONTACT_EMAIL: "",
    },
    include: ["tests/unit/**/*.test.{ts,tsx}", "src/**/*.test.{ts,tsx}"],
  },
});
