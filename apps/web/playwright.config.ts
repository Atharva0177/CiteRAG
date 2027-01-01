import { defineConfig, devices } from "@playwright/test";

/**
 * P6-T01: Playwright runs against the production build (`npm run test:e2e`
 * builds first). All API/SSE traffic is intercepted with the deterministic
 * fixtures in tests/fixtures/api-mocks.ts — no backend, no quota, no flakes.
 */
export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: true,
  retries: 0,
  reporter: [["list"]],
  use: {
    ...devices["Desktop Chrome"],
    baseURL: "http://127.0.0.1:3100",
    // P6-T07: live UC recordings are captured as video (proof artifacts);
    // mocked CI runs stay video-free.
    video: process.env.LIVE_RECORDING === "1" ? "on" : "off",
  },
  webServer: {
    command: "npm run start",
    url: "http://127.0.0.1:3100",
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
});