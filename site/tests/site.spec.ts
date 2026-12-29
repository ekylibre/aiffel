import { pbkdf2Sync } from "node:crypto";
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { parse } from "yaml";

/** Défi ALTCHA de test, peu coûteux, dont la solution est `counter`. */
function contactChallenge(counter: number) {
  const nonce = "00112233445566778899aabbccddeeff";
  const salt = "ffeeddccbbaa99887766554433221100";
  const password = Buffer.alloc(20);
  password.write(nonce, "hex");
  password.writeUInt32BE(counter, 16);
  const derivedKey = pbkdf2Sync(password, Buffer.from(salt, "hex"), 10, 32, "sha256").toString("hex");
  const parameters = { algorithm: "PBKDF2/SHA-256", nonce, salt, cost: 10, keyLength: 32, keyPrefix: derivedKey.slice(0, 32) };
  return { challenge: { parameters, signature: "test" }, derivedKey };
}

const PAGES = ["/", "/fonctionnalites/", "/comparatif/", "/nouveautes/", "/installer/", "/demo/", "/contact/", "/contact/merci/", "/mentions-legales/", "/donnees-personnelles/", "/404.html"];
const changelog = parse(readFileSync(new URL("../../data/changelog.yml", import.meta.url), "utf8"), { version: "1.1" }) as {
  versions: { version: string; entries: { text: string }[] }[];
};
const current = changelog.versions[0]!;

test("même menu que lyvre.org et fourmy.org, « Essayer la démo » en haut à droite", async ({ page }) => {
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "Navigation principale" });
  await expect(nav.getByRole("link")).toHaveText(["Fonctionnalités", "Comparatif", "Nouveautés", "Installer", "Contact"]);
  const demo = page.getByTestId("demo");
  await expect(demo).toBeVisible();
  await expect(demo).toHaveAttribute("href", "/demo/");
  const box = (await demo.boundingBox())!;
  expect(box.x + box.width).toBeGreaterThan(page.viewportSize()!.width * 0.6);
  await page.goto("/demo/");
  await expect(page.getByTestId("demo-open")).toHaveAttribute("href", "https://demo.aiffel.org/demo");
});

test("aucun prix sur le site : le lien Tarifs mène à Ekylibre", async ({ page }) => {
  for (const path of PAGES) {
    await page.goto(path);
    const text = await page.locator("body").innerText();
    expect(text, path).not.toMatch(/\d+[,.]\d{2}\s*€|€\s*HT|par mois/i);
  }
  await page.goto("/");
  await expect(page.getByTestId("pricing")).toHaveAttribute("href", /^https:\/\/ekylibre\.com/);
});

test("version et nouveautés lues dans data/changelog.yml", async ({ page }) => {
  await page.goto("/nouveautes/");
  await expect(page.getByTestId("version")).toHaveText(`Version ${current.version}`);
  await expect(page.getByRole("heading", { level: 2 }).first()).toContainText(current.version);
  const json = await (await page.request.get("/version.json")).json();
  expect(json.version).toBe(current.version);
  await page.locator("details.release-fold summary").first().click();
  await expect(page.locator("details.release-fold .release-body").first()).toBeVisible();
});

test("une page par version et un flux RSS", async ({ page }) => {
  await page.goto(`/nouveautes/${current.version}/`);
  await expect(page.getByRole("heading", { level: 1 })).toContainText(current.version);
  const rss = await (await page.request.get("/nouveautes/rss.xml")).text();
  expect(rss).toContain(`<title>${current.version} · `);
});

test("fonctionnalités : un module par section, lien vers la version d'arrivée", async ({ page }) => {
  await page.goto("/fonctionnalites/");
  await expect(page.getByRole("heading", { level: 2, name: /Fourmy/ })).toBeVisible();
  await page.locator(".feature-since").first().click();
  await expect(page).toHaveURL(/\/nouveautes\/\d{4}\.\d{2}\.\d+\/$/);
});

test("formulaire de contact : champs, piège invisible, consentement, envoi vers /api/contact", async ({ page }) => {
  await page.goto("/contact/");
  await expect(page.getByRole("textbox", { name: "Nom" })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "E-mail" })).toBeVisible();
  await expect(page.getByRole("checkbox")).toBeVisible();
  await expect(page.locator('input[name="website"]')).not.toBeInViewport();
  await expect(page.locator("form#formulaire")).toHaveAttribute("action", "/api/contact");
  expect(Number(await page.locator("#started_at").inputValue())).toBeGreaterThan(0);
  await page.goto("/contact/?erreur=trop");
  await expect(page.getByRole("alert")).toContainText("Trop de messages");
  await page.goto("/contact/?erreur=robot");
  await expect(page.getByRole("alert")).toContainText("anti-robot");
});

test("formulaire de contact : la preuve anti-robot est calculée puis envoyée", async ({ page }) => {
  const { challenge, derivedKey } = contactChallenge(7);
  await page.route("**/api/contact/defi", (route) => route.fulfill({ json: challenge }));
  await page.route("**/api/contact", (route) => route.fulfill({ status: 303, headers: { location: "/contact/merci/" } }));
  await page.goto("/contact/");
  await page.getByRole("textbox", { name: "Nom" }).fill("Camille Martin");
  await page.getByRole("textbox", { name: "E-mail" }).fill("camille@example.org");
  await page.getByRole("textbox", { name: "Message" }).fill("Bonjour, une question.");
  await page.getByRole("checkbox").check();
  const sent = page.waitForRequest((request) => request.method() === "POST");
  await page.getByRole("button", { name: "Envoyer" }).click();
  const fields = new URLSearchParams((await sent).postData()!);
  expect(JSON.parse(atob(fields.get("altcha")!))).toEqual({ challenge, solution: { counter: 7, derivedKey } });
  expect(fields.get("name")).toBe("Camille Martin");
});

test("aucun défilement horizontal", async ({ page }) => {
  for (const path of PAGES) {
    await page.goto(path);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow, path).toBeLessThanOrEqual(0);
  }
});

for (const path of PAGES) {
  test(`accessibilité ${path}`, async ({ page }) => {
    await page.goto(path);
    const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
    expect(violations.map((v) => `${v.id} : ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(", ")}`)).toEqual([]);
  });
}
