# Démo publique d'Aiffel (demo.aiffel.org)

Duke 🦉, l'assistant de la ferme fictive GAEC JOULIN, sur Telegram (bot `duke_demo_farm_bot`) et
sur la page web `https://demo.aiffel.org/demo`. Instance à part, sur Eyona : sa propre base, sa
propre clé d'IA (1 € par jour au plus), aucune donnée de ferme réelle. Stack :
`docker/compose.demo.yml` ; extension : `extensions/aiffel-demo` (son README détaille chaque
réglage).

## 1. Pré-requis

1. **Démo Fourmy en service** (lot W2.6) : `https://demo.fourmy.org` répond, ferme GAEC JOULIN
   chargée, clé de Duke (`FOURMY_DEMO_API_KEY`) acceptée par le MCP.
2. **DNS** chez Gandi : `demo.aiffel.org` vers l'IP d'Eyona (la même que `demo.fourmy.org`).
   Vérifier : `dig +short demo.aiffel.org`.
3. **lan-relay** : alias `demo.fourmy.org` (puis `demo.lyvre.org` au lot W4) sur
   `dokploy-network`, pour que l'app et le worker joignent Fourmy sans sortir du serveur.
   Vérifier depuis un conteneur du réseau :
   `curl -sS -o /dev/null -w '%{http_code}\n' https://demo.fourmy.org/`.
4. **Secrets** dans Infisical (prod) ; à recopier dans l'onglet Environment de Dokploy :

| Variable Dokploy | Origine |
| --- | --- |
| `AIFFEL_TELEGRAM_BOT_TOKEN` | `/demo-aiffel` `TELEGRAM_API_KEY` (bot Duke) |
| `AIFFEL_DEMO_ADMIN_TOKEN` | `/demo-aiffel` `DEMO_ADMIN_TOKEN` (≥ 32 caractères, partagé avec l'orchestration W5) |
| `AIFFEL_S3_ENDPOINT`, `AIFFEL_S3_ACCESS_KEY`, `AIFFEL_S3_SECRET_KEY` | `/demo-aiffel` `AIFFEL_S3_*` (QuObjects, bucket `demo`) |
| `FOURMY_DEMO_API_KEY` | `/demo-shared` |
| `LYVRE_DEMO_SERVICE_KEY` | `/demo-shared` (lot W4 ; vide d'ici là) |
| `AIFFEL_ANTHROPIC_API_KEY` | clé d'IA réservée à la démo (pas celle de app.aiffel.org) |
| `AIFFEL_MASTER_KEY` | à générer : `uv run python -c "from aiffel.vault import generate_key; print(generate_key())"` |
| `AIFFEL_HASH_SALT`, `AIFFEL_TELEGRAM_WEBHOOK_SECRET` | à générer : `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `POSTGRES_PASSWORD`, `AIFFEL_APP_PASSWORD` | à générer, deux valeurs différentes |

Les secrets générés vont aussi dans Infisical `/demo-aiffel`. La base de la démo est remise à
zéro chaque nuit : perdre la clé maître ne coûte qu'un rechargement (`load`), pas de données.

Réglages facultatifs (défauts dans le compose) : `AIFFEL_DEMO_MODEL` (`haiku`),
`AIFFEL_DEMO_DAILY_EUR` (1), `AIFFEL_DEMO_CONTACT` (`https://ekylibre.com`),
`AIFFEL_STT_ENABLED` (`false`), `AIFFEL_PLANTNET_API_KEY` (vide : pas d'analyse de photo).

## 2. Dokploy (Eyona)

Projet `demo-aiffel`, comme ekylibre-billing (règle « registry obligatoire » de la plateforme) :

- application **`aiffel-demo-image`** : source GitHub `ekylibre/aiffel`, branche `main`, build
  Dockerfile `docker/Dockerfile` (contexte `.`), argument `AIFFEL_LOCAL_EXTENSIONS=aiffel-demo`,
  registry `ekylibre_farm`, 0 réplica : elle ne sert qu'à construire et pousser l'image ;
- compose **`aiffel-demo`**, mode **Stack**, chemin `docker/compose.demo.stack.yml` ;
  `AIFFEL_IMAGE` = l'image poussée (`registry.ekylibre.farm/dokploy/<appName de l'image>:latest`),
  `DEMO_NODE` (défaut `ek-node02`), les secrets du § 1 en références
  `${{vault.infisical-prod.<dossier>:<CLE>}}`. Domaine : service `aiffel-demo-app`, port `8000`,
  host `demo.aiffel.org`, HTTPS (Let's Encrypt).

Pour une nouvelle version : déployer `aiffel-demo-image`, puis `aiffel-demo`. La base porte
l'étiquette `ekylibre.backup=false` : `ek-backup` ne la sauvegarde pas (rechargée chaque nuit).
`docker/compose.demo.yml` reste pour l'essai local (`docker compose … up --build`).

## 3. Premier déploiement

1. Déployer l'image puis la stack : `migrate` est rejoué jusqu'à réussir (cœur, puis tables
   `demo_*`), `aiffel-demo-app` et `aiffel-demo-worker` redémarrent jusqu'à ce que le schéma soit prêt.
2. `curl -fsS https://demo.aiffel.org/healthz` et `/readyz`.
3. Charger la ferme, dans le conteneur `aiffel-demo-app` :
   ```bash
   python -m aiffel_demo load            # dernière version publiée de demo-data
   ```
   La sortie doit montrer `fourmy: ok` : la clé de Duke est enregistrée comme connexion Fourmy de
   la ferme de démo (connecteur du cœur, depuis F4). Ou depuis l'extérieur :
   ```bash
   curl -fsS -X POST -H "Authorization: Bearer $AIFFEL_DEMO_ADMIN_TOKEN" https://demo.aiffel.org/demo/reload
   curl -fsS -H "Authorization: Bearer $AIFFEL_DEMO_ADMIN_TOKEN" https://demo.aiffel.org/demo/status
   ```
4. Webhook du bot Duke, dans le conteneur `aiffel-demo-app` : `python -m aiffel.channels.telegram.webhook set`.
5. Essais :
   - Telegram : `/start` à `@duke_demo_farm_bot`, avertissement, puis « Sur quelles parcelles
     y a-t-il du blé cette campagne ? » (US-3, partie Fourmy) ;
   - web : `https://demo.aiffel.org/demo`, même question ; elle apparaît dans le fil public ;
   - questions types, dans le conteneur `aiffel-demo-app` (21 vrais tours, environ 0,03 € avec Haiku) :
     `python -m aiffel_demo golden --out /tmp/duke.md`, puis relire le rapport. Attendu : 21/21 avec
     les bons outils ; pour `ca-ble-parcelles` (US-3), le chiffre d'affaires du blé et ses parcelles,
     les mêmes que `bin/recette.py` de demo-data. Essai local du 03/12/2026 : 21/21, 0,03 €, 2 min ;
   - export S3 du jour, le lendemain : `python -m aiffel_demo export --day AAAA-MM-JJ`, puis
     vérifier l'objet `conversations/AAAA/MM/JJ.jsonl.gz` dans le bucket `demo`.

## 4. Exploitation

- **Remise à zéro** : chaque nuit par l'orchestration de demo-data (lot W5,
  `reload-demos.yml` : Fourmy, puis Aiffel par `POST /demo/reload`). D'ici là, à la main (§3.3).
- **Budget** : au-delà de `AIFFEL_DEMO_DAILY_EUR` (heure de Paris), Duke répond par un message fixe
  jusqu'au lendemain. Dépense du jour :
  `SELECT * FROM aiffel.demo_budget_days ORDER BY day DESC LIMIT 7;`.
- **Journal** : tables `demo_turns` et `demo_tool_calls`, exportées chaque jour dans S3 et purgées
  de la base après 30 jours ; les exports sont gardés 12 mois (purge manuelle du bucket).
- **Mise à jour** : « Redeploy » dans Dokploy ; les migrations de la démo tournent avec celles du
  cœur.

## 5. Dépannage

| Symptôme | Piste |
| --- | --- |
| `load` : `fourmy: erreur …` | démo Fourmy arrêtée, alias lan-relay absent, clé `FOURMY_DEMO_API_KEY` différente de celle chargée dans Fourmy, ou `AIFFEL_FOURMY_ALLOWED_DOMAINS` vide (« Adresse Fourmy non reconnue » : l'alias lan-relay est une adresse privée). |
| `load` : `fourmy: raccordé, mais la clé ouvre la ferme « … »` | la clé de Duke ouvre une autre ferme que celle du jeu : recharger la démo Fourmy. |
| Duke : « la démo n'est pas prête » | ferme pas encore chargée (`load`). |
| Duke : « budget d'IA de la journée dépensé » | budget du jour atteint ; attendre minuit (Paris) ou relever `AIFFEL_DEMO_DAILY_EUR`. |
| `/demo/reload` répond 404 | `AIFFEL_DEMO_ADMIN_TOKEN` vide ou de moins de 32 caractères. |
| Pas d'export S3 | variables `AIFFEL_S3_*` vides, ou clés refusées (403 dans les journaux du worker). |
