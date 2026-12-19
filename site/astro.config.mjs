// Site public aiffel.org, sur le modèle de lyvre.org et fourmy.org (conception des sites, §4.4). Statique, en français.
// Version, nouveautés, fonctionnalités et comparatif viennent de data/*.yml, copiés dans src/data/ par
// scripts/prebuild.mjs : un push sur main suffit à mettre le site à jour.
import { defineConfig } from "astro/config";
import sitemap from "@astrojs/sitemap";

export default defineConfig({
  site: process.env.PUBLIC_SITE_URL ?? "https://aiffel.org",
  trailingSlash: "always",
  output: "static",
  build: { format: "directory" },
  integrations: [sitemap({ filter: (page) => !page.includes("/contact/merci/") })],
  // Aucun script en ligne : la CSP de nginx n'autorise que les fichiers du site (script-src 'self').
  vite: { build: { assetsInlineLimit: 0 } },
});
