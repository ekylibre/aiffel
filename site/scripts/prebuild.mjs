// Prépare la construction du site : copie data/changelog.yml, data/features.yml et data/comparatif.yml dans
// src/data/ (lus par src/lib/data.ts). Les sources ne sont jamais modifiées ici.
import { copyFileSync, mkdirSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const SITE = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const ROOT = resolve(SITE, "..");
mkdirSync(join(SITE, "src/data"), { recursive: true });
for (const name of ["changelog.yml", "features.yml", "comparatif.yml"]) {
  copyFileSync(join(ROOT, "data", name), join(SITE, "src/data", name));
}
console.log("prebuild : données prêtes.");
