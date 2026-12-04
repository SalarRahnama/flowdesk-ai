import { defineConfig, globalIgnores } from "eslint/config";
import js from "@eslint/js";
import next from "@next/eslint-plugin-next";
import typescript from "typescript-eslint";

export default defineConfig([
  globalIgnores([".next/**", "next-env.d.ts", "src/lib/api.generated.ts"]),
  { files: ["**/*.mjs"], ...js.configs.recommended, languageOptions: { globals: { console: "readonly", process: "readonly", URL: "readonly" } } },
  { files: ["scripts/browser-smoke.mjs"], languageOptions: { globals: { document: "readonly", window: "readonly" } } },
  { files: ["scripts/identity-smoke.mjs"], languageOptions: { globals: { document: "readonly", window: "readonly", localStorage: "readonly", sessionStorage: "readonly" } } },
  { files: ["**/*.ts", "**/*.tsx"], extends: [typescript.configs.recommended] },
  { files: ["**/*.ts", "**/*.tsx"], ...next.configs["core-web-vitals"] },
]);
