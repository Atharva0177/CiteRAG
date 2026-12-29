import { fileURLToPath } from "node:url";

import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  // tsconfig keeps jsx:"preserve" for Next's own compiler; the test runner
  // needs the automatic runtime, which the React plugin guarantees.
  plugins: [react()],
  // Mirror tsconfig's "@/*" path alias for tests (Next resolves it natively).
  resolve: {
    alias: { "@": fileURLToPath(new URL(".", import.meta.url)) },
  },
  test: {
    environment: "node",
    include: ["tests/**/*.test.ts", "tests/**/*.test.tsx"],
    exclude: ["tests/e2e/**", "node_modules/**", ".next/**"],
  },
});