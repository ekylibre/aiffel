import { defineConfig, devices } from "@playwright/test";

/** Tests du site construit (astro preview) : parcours et accessibilité, sur ordinateur et sur mobile. */
export default defineConfig({
  testDir: "tests",
  fullyParallel: true,
  reporter: [["list"]],
  use: { baseURL: "http://localhost:4331" },
  // Astro 7 détache « astro preview » : réutiliser le serveur s'il tourne déjà (arrêt : npx astro preview stop).
  webServer: { command: "npx astro preview --port 4331", port: 4331, reuseExistingServer: true },
  projects: [
    { name: "ordinateur", use: { ...devices["Desktop Chrome"] } },
    { name: "mobile", use: { ...devices["Pixel 7"] } },
  ],
});
