// Adresses et éditeur du site. Les adresses viennent des variables de construction (docker/site.Dockerfile),
// avec les valeurs de production par défaut.
export const SITE_URL = import.meta.env.PUBLIC_SITE_URL ?? "https://aiffel.org";
export const DEMO_URL = import.meta.env.PUBLIC_DEMO_URL ?? "https://demo.aiffel.org/demo";
export const REPO_URL = "https://github.com/ekylibre/aiffel";
export const DOC_URL = `${REPO_URL}/blob/main/docs`;
export const CONTACT_EMAIL = import.meta.env.PUBLIC_CONTACT_EMAIL ?? "contact@aiffel.org";
/** Tarifs du service hébergé : publiés par Ekylibre, jamais écrits sur ce site (décision du 18/12/2026). */
export const PRICING_URL = import.meta.env.PUBLIC_PRICING_URL ?? "https://ekylibre.com";
export const FOURMY_URL = "https://fourmy.org";
export const LYVRE_URL = "https://lyvre.org";

export const NAV = [
  { href: "/fonctionnalites/", label: "Fonctionnalités" },
  { href: "/comparatif/", label: "Comparatif" },
  { href: "/nouveautes/", label: "Nouveautés" },
  { href: "/installer/", label: "Installer" },
  { href: "/contact/", label: "Contact" },
];
