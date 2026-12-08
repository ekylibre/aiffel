# Point d'avancement Aiffel — 2026-12-08

> Produit par `/sc:brainstorm` le 2026-12-08.
> Sources :
> - le dépôt `aiffel` : 102 commits, dernier commit #45 du 2026-12-03 ;
> - les dépôts locaux `fourmy` et `lyvre`, ainsi que `fourmy-staging` et `lyvre-staging` ;
> - les documents du dossier Drive « Ekylibre » : PROJETS, OFFRE_SAAS, INFRA, AGENTS et COMMUNICATION.
>
> Les specs qui en découlent sont dans `docs/requirements.md` §10.

## 1. Où en est Aiffel

| Bloc | État | Repère |
|---|---|---|
| Phase 1 (A1–A7) : Telegram, boucle d'outils, coffre, RLS, audit chaîné, écritures validées, vocal, photo Pl@ntNet, mémoire, modèle par ferme | ✅ | `claudedocs/workflow_phase1_prototype.md` |
| Extensions : commandes, routes, outils, crédit, hooks `on_tool_call` / `on_turn` | ✅ | #43 (2026-12-03) |
| **T1** Billing sorti du cœur, client installé par `AIFFEL_EXTENSIONS` | ✅ côté Aiffel | #40 ; billing déployé en live et en test depuis le 02/12 |
| **T2** Connecteur Fourmy dans le cœur | ⏳ **Débloqué, pas commencé** | API et MCP de Fourmy livrés (lots AM6–AM8, 27–28/11) ; voir §3 |
| **T3** Mode libre (`compose.libre.yml`, image publique) | ✅ (sauf T3-4 et T3-6, liés à T2) | #36, #37 |
| **T4** Lyvre en lecture (21 outils, exploitant seul) | ✅ | #41 ; il reste l'essai avec une vraie clé sur `lyvre.org` |
| **T5** Vitrine ekylibre.com | 🚧 | les prix du pack ne sont pas fixés |
| **Démo** `demo.aiffel.org` (Duke, GAEC JOULIN) | ✅ en service depuis le 03–04/12 | recette 13/13, golden 21/21 (Haiku, 0,03 €) ; **restent** US-5 (export S3 du lendemain) et l'alerte Telegram du workflow |
| Tests | ✅ 251 réussis, 1 ignoré (15 s) | `uv run pytest -q`, 2026-12-08 |

**Constat principal.** Le connecteur Fourmy existe déjà, mais seulement dans l'extension de démo :
`extensions/aiffel-demo/src/aiffel_demo/fourmy.py` (client MCP, schémas figés `fourmy_tools.json`,
`fourmy_proposer_intervention` en `propose`). Le cœur, lui, a encore le connecteur Ekylibre. La T2
consiste surtout à **remonter ce client dans le cœur** et à y ajouter l'appairage (clé ou OAuth).

## 2. Ce qui a bougé autour d'Aiffel depuis l'ADR-10

| Sujet | Nouveauté | Source |
|---|---|---|
| Identité | Keycloak `id.ekylibre.farm` en service depuis le 02/12, avec deux realms (`ekylibre-farm` en production, `ekylibre-dev` en staging). **Client OIDC `aiffel` déjà déclaré** (confidentiel, PKCE), groupe `app:aiffel` | Drive : Keycloak — exigences, conception et exploitation ; ADR « Identité commune » |
| Provisioning | **Contrat commun v1** `POST /api/v1/provisioning/accounts` (jeton client credentials `billing-provisioning`). Il **remplace** les appels de l'ADR-10 §4.6. Fourmy et Lyvre l'implémentent déjà | Drive : ADR Identité, Staging — conception C-9 ; `fourmy/docs/provisioning.md`, `lyvre-staging/doc/provisioning.md` |
| Domaines | `aiffel.ekylibre.farm` (production), `aiffel.ekylibre-dev.com` (staging), `demo.` et `dev.aiffel.org`, `aiffel.org` (vitrine). **`app.aiffel.org` sera retiré sans redirection** (migration Hostinger → Eyona) | Drive : Plan des domaines (28/11) |
| Staging | Modèle commun : `compose.stack.yml`, `APP_ENVIRONMENT`, bandeau « Recette », `ek-promote`, `GET /health` (`contract: 1`). Fourmy et Lyvre d'abord, Aiffel ensuite | Drive : Staging — exigences, conception et plan |
| Plateforme | « Toute app expose une API et un serveur MCP » : la règle vaut aussi pour Aiffel. Support par Zammad. Hermes (agent de support) en proposition | Drive : Hermes ; Messagerie et Zammad |
| Supervision | Prometheus et Alertmanager en service depuis le 05/12 ; blackbox sonde `demo.aiffel.org` | Drive : guide d'exploitation |
| Fourmy | MCP `/mcp` + REST `/api/v1` (OpenAPI 3.1). Accès par clé `fmy_…` (une ferme) **ou** OAuth 2.1, dont un client `aiffel` pré-déclarable. 15 outils de lecture + `proposer_intervention` + `etat_propositions`. Validation par un `owner` dans « À valider » de Fourmy | `fourmy/docs/acces-externes.md`, `apps/api/src/mcp/` |
| Lyvre | 25 outils d'agent : 21 en lecture (ceux qu'a Aiffel) et **4 en écriture de brouillons** (`create_purchase_draft`, `attach_document`, `create_supplier`, `create_entry_draft`). Usage prioritaire demandé par Lyvre : saisie d'achats et de dépenses | `lyvre/doc/api_mcp.md`, `claudedocs/besoins_api_mcp_aiffel.md` |
| Positionnement | Face au guide SMAG : « le tracteur saisit, vous validez ». Le registre phyto électronique est obligatoire au 01/01/2027. Liste de **ce que Duke ne doit pas promettre** | Drive : Fourmy face au guide SMAG (05/12) |

## 3. Prochaines étapes proposées (par priorité)

1. **T2 : connecteur Fourmy dans le cœur.**
   - Partir de `aiffel_demo/fourmy.py`.
   - Appairage par clé `fmy_…` par ferme (Q20), sans OAuth.
   - Dépôt direct des propositions, sans bouton Valider (Q17 b) : `PendingAction`, `/droits` et ADR-04 sont retirés.
   - Retirer le connecteur Ekylibre.
   - Duke passe dans le cœur (Q19).
2. **Identité et provisioning : entrée d'Aiffel dans la plateforme.**
   - Client OIDC générique.
   - Liaison Telegram ↔ `(issuer, sub)`.
   - Route de provisioning v1 + `GET /health`.
   - Remplacer `AIFFEL_BILLING_API_URL` et les appels de l'ADR-10 §4.6 dans la doc.
3. **Staging d'Aiffel** sur le modèle de Fourmy et Lyvre, puis migration de `app.aiffel.org` vers `aiffel.ekylibre.farm`.
4. **Démo** : finir US-5 et l'alerte Telegram ; mettre à jour le dépôt local `lyvre` (8 commits de retard) et régénérer l'instantané des outils.
5. **Brouillons dans Lyvre** (Q18 : oui) : ajouter les 4 outils de brouillon, en commençant par la photo de facture, et réécrire `test_no_lyvre_write_tool` avec une liste fermée.

## 4. Incohérences relevées dans les documents (à corriger à la source)

- L'URL de production `app.aiffel.org` figure encore dans le mémo SaaS et dans les exigences de la démo ; la décision du 28/11 l'a remplacée.
- L'ADR « Identité commune » prévoit un realm et deux instances, alors que deux realms et une instance ont été réalisés. Son statut est resté « brouillon du 27/11 ».
- Les exigences de la démo (A1) prévoient des « pièces dans Lyvre » avec validation, alors que l'exploitation et le CLAUDE.md disent Lyvre en lecture seule.
- La conception de la démo place le connecteur Lyvre (MCP) dans l'extension, alors que le dépôt l'a dans le cœur et passe par les outils REST.
- L'étiquette d'exclusion des sauvegardes est écrite `ek-backup.skip=true` dans la conception de la démo et `ekylibre.backup=false` dans son exploitation.
- Fourmy : les instructions du serveur MCP disent « en lecture seule », ce qui contredit `proposer_intervention` (`apps/api/src/mcp/server.ts:87`).
- Fourmy : le point ouvert #60 « Serveur MCP pour Aiffel » est obsolète.
- La démo n'a pas sa propre clé S3 : elle réutilise les clés `S3_STGS_*`, qui ouvrent aussi le bucket infra. Le staging (N6) interdit de refaire ce choix.

## 5. Décisions du 2026-12-08

- Q17 : option b. Validation dans Fourmy seulement ; le bouton Valider d'Aiffel est retiré.
- Q18 : oui, Aiffel écrit des brouillons dans Lyvre.
- Q19 : Duke est le nom de l'agent d'Aiffel.
- Q20 : accès à Fourmy par une clé par ferme.

Ces décisions sont détaillées dans `docs/requirements.md` §10.7bis et §10.8.
