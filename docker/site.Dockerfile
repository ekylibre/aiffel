# Site public aiffel.org (site/, docs/ops/site.md). Construit par Dokploy depuis le dépôt à chaque push sur main :
# version, nouveautés, fonctionnalités et comparatif viennent de data/*.yml, sans historique Git.
# Exclusions propres à cette image : docker/site.Dockerfile.dockerignore (liste blanche).
FROM node:22-slim AS build
WORKDIR /repo/site
COPY site/package.json site/package-lock.json ./
RUN npm ci --no-audit --no-fund
WORKDIR /repo
COPY data/changelog.yml data/features.yml data/comparatif.yml data/
COPY site site
ARG PUBLIC_SITE_URL=https://aiffel.org
ARG PUBLIC_DEMO_URL=https://demo.aiffel.org/demo
ARG PUBLIC_PRICING_URL=https://ekylibre.com
ENV PUBLIC_SITE_URL=$PUBLIC_SITE_URL PUBLIC_DEMO_URL=$PUBLIC_DEMO_URL PUBLIC_PRICING_URL=$PUBLIC_PRICING_URL
WORKDIR /repo/site
RUN npm run build

FROM nginx:1.31.2-alpine
# Gabarit : CONTACT_UPSTREAM est remplacé au démarrage. Défaut : le service commun d'Eyona.
ENV CONTACT_UPSTREAM=http://site-contact:5000
RUN rm /etc/nginx/conf.d/default.conf
COPY docker/site.nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=build /repo/site/dist /usr/share/nginx/html
EXPOSE 80
