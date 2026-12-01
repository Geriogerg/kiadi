import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";
import prettier from "eslint-config-prettier/flat";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  // Formatting belongs to Prettier: turn off the ESLint rules that would conflict.
  prettier,
  globalIgnores([".next/**", "out/**", "build/**", "next-env.d.ts", "src/lib/api/**"]),
]);

export default eslintConfig;
