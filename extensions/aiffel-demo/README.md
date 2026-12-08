# aiffel-demo

Démo publique d'Aiffel : Duke, l'assistant du GAEC JOULIN, sur le jeu de démonstration
[ekylibre/demo-data](https://github.com/ekylibre/demo-data) (CC-BY-SA-4.0). Inactive hors d'une
instance de démo.

| Variable | Rôle |
|---|---|
| `AIFFEL_DEMO=1` | active l'extension |
| `DEMO_FOURMY_URL` | Fourmy de la démo (défaut `https://demo.fourmy.org`) |
| `FOURMY_DEMO_API_KEY` | clé `fmy_…` de Duke, la même que celle du chargeur de Fourmy (obligatoire) |
| `AIFFEL_FOURMY_ALLOWED_DOMAINS` | réglage du cœur ; `["fourmy.org"]` dans `compose.demo.yml` (l'alias lan-relay de `demo.fourmy.org` est une adresse privée) |
| `DEMO_LYVRE_URL` | Lyvre de la démo (défaut `https://demo.lyvre.org`) |
| `LYVRE_DEMO_SERVICE_KEY` | clé `lyv_…` de lecture du dossier de démo (sans elle : pas d'outils Lyvre) |
| `AIFFEL_DEMO_ADMIN_TOKEN` | jeton de `POST /demo/reload` et `GET /demo/status` (32 caractères au moins) |
| `AIFFEL_DEMO_CONTACT` | contact affiché dans l'avertissement aux visiteurs (facultatif) |
| `AIFFEL_DEMO_WEB_HOURLY` | questions par heure et par visiteur du chat web (défaut 30) |
| `AIFFEL_S3_ENDPOINT`, `AIFFEL_S3_BUCKET` (`demo`), `AIFFEL_S3_PREFIX` (`conversations/`), `AIFFEL_S3_REGION`, `AIFFEL_S3_ACCESS_KEY`, `AIFFEL_S3_SECRET_KEY` | export quotidien du journal (stockage compatible S3, adressage par chemin) ; sans eux, pas d'export ni de purge |
| `AIFFEL_DEMO_MODEL` (`haiku`) | modèle de la ferme de démo (clé du catalogue de /modele : Claude Haiku 5.5 par défaut), fixé à chaque chargement |
| `AIFFEL_DEMO_DAILY_EUR` (1), `AIFFEL_DEMO_EUR_PER_USD` (0,95), `AIFFEL_DEMO_PRICES` | budget d'IA par jour (heure de Paris), conversion, prix propres en JSON (`{"modèle": {"input", "output", "cache_read", "cache_write"}}`, $/M jetons) |
| `DEMO_DATA_REPO`, `AIFFEL_DEMO_CACHE_DIR` | dépôt du jeu (défaut `ekylibre/demo-data`) et cache des archives |

Les visiteurs sont pseudonymisés dans le journal par un HMAC dont la clé est `AIFFEL_HASH_SALT`.

Ce qu'elle ajoute (lots W3.2 à W3.8) :

- Fourmy par le **connecteur du cœur** (F4) : le chargement enregistre `FOURMY_DEMO_API_KEY` comme
  connexion Fourmy de la ferme de démo (`FourmyService.connect`, clé chiffrée dans le coffre, au nom
  d'un utilisateur technique « Chargeur de la démo »). Les outils `fourmy_<nom>`, le dépôt des
  propositions et leur suivi sont ceux du cœur ; l'extension n'a plus de client Fourmy ;
- journal des échanges (`demo_turns`, `demo_tool_calls`) par les crochets `on_turn` et
  `on_tool_call` du cœur ; tables `demo_state`, `demo_budget_days`, `demo_exports` ;
- outils `lyvre_<nom>` de la démo (lecture seule, clé de service) : mêmes noms que ceux du cœur,
  qu'ils remplacent, mais ouverts aux visiteurs salariés et limités à la ferme de démo ;
- lignes « Lyvre : connecté » et « ferme de démonstration partagée » dans le contexte du prompt de la
  ferme de démo (« Fourmy : connecté » vient du cœur) ;
- chargement idempotent (`python -m aiffel_demo load [--ref TAG | --path DIR]`, `POST /demo/reload`) :
  partie `aiffel/` du jeu vérifiée par le manifeste ; ferme d'Aiffel au même identifiant que la
  ferme Fourmy, créée puis remise à zéro (conversations, propositions, mémoire, adhésions ; le
  journal d'audit est conservé) ; raccordement de Fourmy (connexion remplacée et remise `active`)
  et vérification que Lyvre répond. Les alias de
  `farm.yml` ne sont pas chargés : ils répètent les noms de Fourmy ;
- visiteurs sans appairage (crochet `on_unpaired`) : au premier message, Telegram ou web,
  l'avertissement (fil public, conservation 12 mois, contact) puis un « Visiteur NNNN » salarié
  de la ferme, sans droit de valider ; la question suivante part à Duke. Visiteurs et identités
  supprimés à chaque rechargement ;
- chat web `/demo` (page, `POST /demo/api/start`, `POST /demo/api/messages`, `GET /demo/api/feed`
  pour le fil public des 50 derniers échanges, rafraîchi toutes les 15 s) : cookie signé, en-tête
  `X-Demo` exigé, une question à la fois, quota horaire, 4 tours web simultanés au plus ;
- export du journal (tâche horaire du worker) : la veille (heure de Paris) vers
  `<bucket>/<préfixe>AAAA/MM/JJ.jsonl.gz`, une fois (`demo_exports`), puis purge des tours de plus
  de 30 jours déjà exportés. Commandes : `python -m aiffel_demo export --day J [--force]`,
  `python -m aiffel_demo to-eval --day J` (ou `--file`) : candidats au format du corpus de
  `tests/eval`, à annoter avant d'entrer dans le banc. L'effacement après 365 jours se fait sur le
  stockage (`rclone delete --min-age 365d`, QuObjects ne gardant pas la règle de cycle de vie) ;
- budget de la démo (`credit_policy`, `on_usage`) : coût de chaque tour calculé à partir des
  jetons (entrée, sortie, cache lu et écrit) et d'une table de prix, cumulé par jour dans
  `demo_budget_days` et noté dans `demo_turns.cost_eur` ; au-delà du budget, message fixe de Duke
  jusqu'au lendemain ; sinon plafond de jetons du tour = reste du jour au prix de l'entrée du
  modèle de la plateforme (`AIFFEL_LLM_MODEL`). Un modèle inconnu est compté au prix du plus cher.
  Avec 1 € : quelques dizaines de tours sur Claude Opus 5.5, plusieurs centaines sur Haiku 5.5. ;
- persona de la démo (`runtime/`, chargé par-dessus Duke du cœur avec `runtime_dir`) : agent
  (ferme fictive GAEC JOULIN, visiteurs), règle `06-demo.md` (démonstration publique) et
  `consulter-compta` (Lyvre ouvert à tous les visiteurs). Le reste (sources, dépôt des
  propositions, savoir-faire Fourmy) est celui du cœur depuis F4 ;
- vingt et une questions types (`golden.yaml`) : `python -m aiffel_demo golden --out duke.md` les pose
  à l'instance comme des visiteurs web et écrit un rapport (outils appelés, réponse, coût, durée).
  Ce sont de vrais tours : quelques centimes sur Haiku 5.5, comptés dans le budget du jour, et
  visibles dans le fil public jusqu'à la remise à zéro.

Développement :

```bash
uv run --with-editable ./extensions/aiffel-demo pytest -q extensions/aiffel-demo/tests
```
