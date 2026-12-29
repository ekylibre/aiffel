# Site public aiffel.org

Site statique (Astro), sur le modèle de lyvre.org et fourmy.org : même menu (Fonctionnalités,
Comparatif, Nouveautés, Installer, Contact) et bouton « Essayer la démo » vers
`https://demo.aiffel.org/demo`. Aucun prix : le lien « Tarifs » mène au site d'Ekylibre, qui publie
les tarifs du service hébergé (`PUBLIC_PRICING_URL`).

## 1. Contenu

| Source | Page |
| --- | --- |
| `data/changelog.yml` | version du pied de page, `/nouveautes/`, une page par version, `/nouveautes/rss.xml`, `/version.json` |
| `data/features.yml` | accueil (points forts, logiciels raccordés, publics) et `/fonctionnalites/` |
| `data/comparatif.yml` | `/comparatif/` |
| `site/src/pages/*.astro` | textes fixes : installer, démo, contact, mentions légales, données personnelles |

Versions au format `AAAA.MM.N` (année, mois, rang dans le mois), la plus récente en tête. Une entrée
`action` décrit ce qu'il faut faire en mettant à jour une installation libre. Les entrées à venir vont
sous `next` : elles ne sont pas publiées. Un push sur `main` suffit à mettre le site à jour.

## 2. En local

```bash
cd site
npm ci
npm run dev            # http://localhost:4321
npm run build && npm run typecheck
npx playwright install chromium && npm run e2e   # parcours et accessibilité (axe), ordinateur et mobile
npx astro preview stop # Astro 7 détache le serveur de prévisualisation lancé par les tests
```

## 3. Formulaire de contact

Le formulaire poste sur `/api/contact`. Le nginx du site (`docker/site.nginx.conf`) relaie cette seule
adresse vers `${CONTACT_UPSTREAM}` (défaut `http://site-contact:5000`), avec l'en-tête
`X-Contact-Site: aiffel`. `site-contact` est le service commun d'Eyona (dépôt
ekylibre-supervision) : il envoie le message à `contact-aiffel@ekylibre.com`, que Zammad range dans
le groupe Contact avec les étiquettes `aiffel` et `site`. Réponse : redirection vers `/contact/merci/`,
ou retour au formulaire avec `?erreur=champs|trop|service`. Si le service ne répond pas, nginx
renvoie vers `/contact/?erreur=service`.

**Preuve anti-robot** : à l'envoi, la page demande un défi à `/api/contact/defi` et joint la solution (`src/lib/preuve.ts`, ALTCHA). Le formulaire demande donc JavaScript. `site-contact` l'exige pour les sites listés dans sa variable `CONTACT_ALTCHA_SITES`.

## 4. Sur Eyona (Dokploy)

Projet `demo-aiffel`, à côté de la démo :

- application **`aiffel-site-image`** : source GitHub `ekylibre/aiffel`, branche `main`, build
  Dockerfile `docker/site.Dockerfile` (contexte `.`), registre `registry.ekylibre.farm`, 0 réplique
  (elle ne sert qu'à construire l'image) ; chemins surveillés `site/**`, `data/**`,
  `docker/site.*` ;
- compose **`aiffel-site`**, mode Stack, fichier `docker/compose.site.stack.yml`, variable
  `AIFFEL_SITE_IMAGE` (image poussée par l'application) ; domaines `aiffel.org` et `www.aiffel.org`
  → service `site`, port 80, HTTPS Let's Encrypt. nginx redirige `www` vers le domaine nu.

Bascule : **d'abord le DNS** (enregistrements `A` de `@` et `www` chez Gandi vers l'IP d'Eyona), puis
les domaines dans Dokploy. Dans l'autre ordre, Let's Encrypt valide contre l'ancienne adresse, et un
redéploiement ne relance pas la demande : il faut supprimer puis recréer les domaines.

Vérifier après la bascule :

```bash
curl -sI https://aiffel.org/ | head -1
curl -s https://aiffel.org/version.json
curl -sI https://www.aiffel.org/ | grep -i location
```
