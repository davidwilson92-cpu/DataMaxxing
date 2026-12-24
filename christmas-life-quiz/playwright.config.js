import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests",
  testMatch: "browser.spec.js",
  timeout: 120000,
  use: { headless: true, channel: "chrome" },
  reporter: "list",
});
