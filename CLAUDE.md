# CLAUDE.md

Aiffel est un orchestrateur conversationnel qui fédère les logiciels d'une exploitation agricole
(Fourmy, Lyvre, Lexicon et d'autres) derrière Telegram, puis le web et le mobile. Il s'utilise en
auto-hébergement libre (image publique `ghcr.io/ekylibre/aiffel:main`, BYO strict) ou via
l'abonnement hébergé d'Ekylibre SAS (Aiffel + Fourmy + Lyvre, facturé par `ekylibre-billing`).

- Exigences (brainstorm v0.1, à relire sous l'angle du pivot ADR-10) : `docs/requirements.md`
- Architecture phase 1 (ADR) : `docs/architecture/phase1.md`
- Architecture du pivot (ADR-10, supersède ADR-07) : `docs/architecture/pivot_fourmy_billing.md`
- Plan d'implémentation phase 1 : `claudedocs/workflow_phase1_prototype.md`
- Plan d'implémentation du pivot (état des tranches) : `claudedocs/workflow_pivot_fourmy_billing.md`
- Installation libre (mode auto-hébergé) : `docs/ops/install-libre.md`
- Déploiement Dokploy (offre hébergée) : `docs/ops/dokploy.md` ; démo publique : `docs/ops/demo.md`

## Pivot ADR-10 (fusionné le 2026-11-20)

Aiffel lit la ferme dans Fourmy (gestion agricole) et la comptabilité dans Lyvre (lecture, et
brouillons à vérifier). Tranches livrées : T1 (planning, test d'isolation, rename du sous-module),
T2 (Fourmy et Duke, lots F1 à F6 : le connecteur Ekylibre est retiré), T3 (mode auto-hébergé :
`docker/compose.libre.yml`, docs, workflow `publish.yml`) et T4 (Lyvre). En attente : T5 (vitrine
ekylibre.com).

Depuis F3 (ADR-12), Aiffel ne valide plus rien : il **dépose** des propositions dans Fourmy et des
brouillons dans Lyvre, qu'un humain valide dans le logiciel cible.

## Commandes

```bash
uv sync                                        # dépendances (Python 3.12 géré par uv)
uv sync --extra stt                            # + transcription des vocaux (faster-whisper)
uv run pytest -q                               # tests
uv run ruff check . && uv run ruff format .    # lint et format
uv run mypy aiffel                             # typage (strict sur vault/, actions/, tools/)
docker compose -f docker/compose.dev.yml up -d db   # Postgres local sur 127.0.0.1:5442
uv run alembic upgrade head                    # migrations (AIFFEL_MIGRATION_DATABASE_URL, propriétaire)
uv run uvicorn aiffel.app.main:app --reload    # application en local (rôle aiffel_app)
uv run python -m aiffel.worker                  # worker de la file des messages entrants
uv run python -m aiffel.channels.telegram.poll  # dev : Telegram en polling (bot de test, sans webhook)
docker build -f docker/Dockerfile -t aiffel .  # image
docker compose -f docker/compose.dokploy.yml config   # vérifie la stack de production (Dokploy)
```

Déploiement : `docker/compose.dokploy.yml` est la stack Dokploy (db, migrate, app, worker). Le
service `migrate` lance `python -m aiffel.db.deploy` (alembic + mot de passe `aiffel_app`). Après
le déploiement : `python -m aiffel.channels.telegram.webhook set` enregistre le webhook.

## Organisation

| Dossier | Rôle |
|---|---|
| `aiffel/app/` | FastAPI : webhook Telegram, mini web de raccordement |
| `aiffel/channels/` | Adaptateurs de canaux (Telegram) |
| `aiffel/orchestrator/` | Boucle d'outils, `LLMProvider`, chargement des skills et des rules |
| `aiffel/tools/` | Passerelle d'outils : registre, contexte ferme, filtrage par rôle et capacités |
| `aiffel/connectors/` | Fourmy (MCP, clé `fmy_…` par ferme, liste fermée d'outils), Lyvre (outils d'agent REST, clé `lyv_…`, liste fermée), Lexicon (client MCP), Pl@ntNet |
| `aiffel/hooks/` | Hooks déterministes : `pre_tool`, `pre_write`, `post_tool`, `on_turn_end` |
| `aiffel/vault/` | `SecretStore` (chiffrement d'enveloppe) |
| `aiffel/db/` | SQLAlchemy 2, migrations Alembic |
| `runtime/` | Contenu agent au format ECC (`agents/`, `skills/`, `rules/`) : du texte, pas de code |

## Règles non négociables

1. **Aucune écriture définitive dans un logiciel tiers** (ADR-12, qui remplace ADR-04) : Aiffel lit,
   et ne fait que des **dépôts** de la liste fermée `DEPOSITS` (`aiffel/tools/deposits.py`) : des
   propositions (Fourmy) ou des brouillons (Lyvre) qu'un humain valide **dans le logiciel cible**.
   Les clients des connecteurs refusent tout autre nom d'outil avant le réseau. Ajouter un dépôt est
   une décision d'architecture.
2. **Le modèle ne voit jamais un secret ni un `farm_id`** : la passerelle d'outils injecte le contexte de
   ferme et le connecteur déchiffre le secret au moment de l'appel (ADR-01, ADR-06).
3. **Pas d'outil générique** pour l'agent : ni shell, ni fichiers, ni HTTP libre.
4. **Logs** : jamais de contenu utilisateur, de jeton, d'email ou de `chat_id` en clair (`aiffel/logging.py`).
5. Les tests `tests/isolation/` sont **bloquants** : `test_deposits_only.py` (seuls les dépôts
   listés), `test_core_vs_billing.py` (le cœur n'importe jamais une extension), l'isolation des
   fermes. Bloquant aussi : `tests/unit/test_lyvre_tools.py::test_lyvre_tools_read_or_draft` (outils
   Lyvre = lectures ∪ brouillons de `DEPOSITS`, rien d'autre). Non bloquant :
   `tests/unit/test_no_ekylibre.py` (mentions d'Ekylibre restantes dans `aiffel/` et `runtime/`).

## Base de données

- Schéma `aiffel`. Les migrations tournent avec le **propriétaire** ; l'application se connecte avec le
  rôle **`aiffel_app`**, créé `NOLOGIN` par la migration. Au déploiement :
  `ALTER ROLE aiffel_app LOGIN PASSWORD '...'`.
- Données d'une ferme : toujours via `farm_session(sessions, farm_id)`, ce qui fixe `aiffel.farm_id`
  pour la RLS. Seule exception inter-fermes : la fonction `aiffel.farms_of_user(user_id)`.
- `audit_log` : `INSERT` et `SELECT` seulement pour l'application ; empreintes chaînées calculées par
  un trigger ; vérification par `aiffel.db.audit.verify_chain`.
- Clé maître : `AIFFEL_MASTER_KEY=1:<clé>` (générer avec
  `uv run python -c "from aiffel.vault import generate_key; print(generate_key())"`). **La perdre rend
  tous les secrets illisibles** : il faut une copie hors ligne.

## Agent (A4)

- L'agent s'appelle **Duke 🦉**, « l'assistant Aiffel de votre ferme » (F4) : persona générique dans
  `runtime/agents/assistant/AGENT.md`, sans nom de ferme (il vient de la partie volatile). Le
  produit reste Aiffel. Les savoir-faire de données passent par les outils `fourmy_*`
  (`consulter-donnees`, `enregistrer-intervention`, `verifier-conformite`).
- Boucle d'outils maison sur l'API Messages (`aiffel/orchestrator/`), modèle `AIFFEL_LLM_MODEL`
  (Claude Opus 5.5 par défaut), effort `AIFFEL_LLM_EFFORT`, repli serveur `fallbacks: "default"`.
- Prompt système = partie **stable** (agent, règles, index des savoir-faire : mise en cache, identique
  pour toutes les fermes) + partie **volatile** (nom de ferme, rôle, date, alias confirmés). Ne jamais
  y mettre d'identifiant interne, de secret ou d'horodatage dans la partie stable.
- Ajouter un outil : un `ToolSpec` dans `aiffel/tools/catalog.py` (modèle Pydantic en entrée, `ToolOutput`
  avec sa source). `access="write"` est toujours refusé ; `access="propose"` exige `deposit`, un couple
  de `DEPOSITS` (sinon `ToolConfigurationError` au démarrage) ; `access="local"` garde une suggestion
  dans Aiffel, confirmée par un bouton hors modèle (mémoire).
- Un outil n'interrompt jamais le tour : il lève `ToolFailure`, que le modèle voit. Une clé Fourmy ou
  Lyvre refusée (401) pendant le tour bloque les appels suivants au même logiciel
  (`ctx.fourmy_refused`, `ctx.lyvre_refused`) ; l'orchestrateur marque la connexion « à
  reconnecter » puis ajoute le message de reconnexion après la réponse.
- Schémas des outils Lexicon figés dans `aiffel/connectors/lexicon/tool_schemas.json` (cache de prompt).
- Dépôts (F3, ADR-12) : `fourmy_proposer_intervention` dépose une proposition ; le code inscrit
  l'auteur en tête du `message`, garde le dépôt dans `deposits` (résumé **généré par le code** à partir
  de la réponse de Fourmy) et l'inscrit au journal (`deposit.created`). Jamais de nouvel essai
  automatique d'un dépôt. Qui valide : celui que Fourmy désigne (plus de `/droits` dans Aiffel).
- Suivi (`aiffel/deposits.py`) : le worker lance `DepositTracker` toutes les 15 min ; un appel
  `etat_propositions` par ferme qui a des dépôts en attente (moins de 90 jours), verrou
  `FOR UPDATE SKIP LOCKED`, message à l'auteur généré par le code (commentaire du responsable cité
  comme une donnée). Ferme à la clé refusée ou suspendue : sautée.

## Mémoire de la ferme (F-MEM)

- `aiffel/memory.py` : alias de parcelles (« les Grands Champs » = parcelle Fourmy). L'agent les
  propose avec l'outil `memoire_proposer_alias` (parcelle vérifiée dans Fourmy ; `access="local"`) ; rien n'est
  retenu avant le bouton « Retenir » (`mem:y:<id>`, traité hors modèle). Seuls les faits confirmés
  entrent dans la partie volatile du prompt.
- `/memoire` liste ce qui est retenu ; l'exploitant seul peut l'effacer (`mem:rm:<id>`). Un même
  nom usuel ne désigne qu'une parcelle : le confirmer pour une autre remplace l'ancien.

## Vocal (A6)

- `aiffel/voice.py` : `VoiceService` (durée maximale vérifiée **avant** le téléchargement, durée
  transmise aux extensions sous le modèle `stt`) et `WhisperTranscriber` (configuration de Duke :
  *small*, `int8`, CPU, `fr`, VAD, `beam_size=5`). Le modèle se charge au premier vocal.
- L'audio reste en mémoire et n'est jamais écrit sur disque ; PyAV décode l'OGG/Opus (pas de ffmpeg).
- La transcription est renvoyée à l'utilisateur (« J'ai compris : … ») puis traitée comme un texte,
  marqué `transcribed` : le modèle est prévenu que des mots peuvent être mal reconnus.

## Photos (Pl@ntNet, factures Lyvre)

- Une photo envoyée sur Telegram est téléchargée **en mémoire** (`AIFFEL_PHOTO_MAX_BYTES`, 10 Mo),
  après les contrôles d'accès et de crédit, et jamais écrite sur disque. Sa légende sert de question.
- **Le modèle ne voit pas la photo** : elle reste dans `ToolContext.photos`, que lisent seuls les
  outils `plantnet_identifier_maladie` et `plantnet_identifier_espece` (exigence `plantnet` :
  proposés seulement quand le message porte une photo et que `AIFFEL_PLANTNET_API_KEY` est définie)
  et `lyvre_joindre_photo` (exigence `lyvre_photo` : exploitant dont la clé Lyvre écrit dans les
  Achats). La photo n'est téléchargée que si l'un d'eux peut servir. Le modèle choisit selon la
  légende (savoir-faire `diagnostiquer-photo` ou `saisir-facture`).
- Client : `aiffel/connectors/plantnet/client.py` (clé de la plateforme en paramètre `api-key`,
  jamais dans les erreurs ni les journaux). Savoir-faire `runtime/skills/diagnostiquer-photo` :
  nuance selon le score, cite Pl@ntNet, aucun traitement prescrit sur la seule photo.

## Fourmy (T2)

- Connecteur `aiffel/connectors/fourmy/client.py` (MCP, clé `fmy_…` par ferme dans `x-api-key`,
  **liste fermée** d'outils : lectures de l'instantané `tool_schemas.json`, régénéré par
  `scripts/sync_fourmy_tools.py`, plus le dépôt `proposer_intervention`). Service `aiffel/fourmy.py` (connexion
  `connector='fourmy'`, `tenant` = ferme Fourmy, `scopes` = outils ouverts). Outils `fourmy_<nom>`.
- Appairage (`PairingService.complete_fourmy`, page `/connect`, seul raccordement depuis F6) : la clé
  crée ou retrouve la ferme ; la personne devient exploitante (`FIRST_MEMBER_ROLE`, hypothèse H1).
  `/inviter` donne un lien `t.me/<bot>?start=<code>` (48 h, usage unique) : `/start <code>` ajoute
  un salarié. `/fourmy` (exploitant) change la clé, de la même ferme Fourmy seulement. `/ferme`
  liste les parcelles lues dans Fourmy, sans passer par le modèle.
- Adresse de Fourmy : `https`, adresses IP publiques seulement (SSRF) ; `AIFFEL_FOURMY_ALLOWED_DOMAINS`
  la restreint (vide : mode libre), `AIFFEL_FOURMY_DEFAULT_URL` la propose.
- Tests : `tests/fake_fourmy.py`, vrai serveur MCP en mémoire (`httpx2.ASGITransport`) ;
  `tests/paired_farm.py` appaire une ferme (exploitant, puis salarié invité) pour les tests.
- Banc de Duke : `uv run python -m tests.eval.run_golden` (vrai modèle, 19 questions de
  `tests/eval/golden.yaml` sur la ferme fictive de `tests/eval/golden.py`, score sur les outils
  appelés ; rapport dans `tests/eval/reports/`).
- Démo : `aiffel_demo load` enregistre la clé de Duke comme connexion Fourmy de la ferme de démo ;
  l'extension n'a plus de client Fourmy (instance de démo : `AIFFEL_FOURMY_ALLOWED_DOMAINS`).

## Comptabilité (Lyvre, T4 et F5)

- Raccordement par l'exploitant : `/lyvre` sur Telegram (`aiffel/channels/lyvre_menu.py`) envoie un
  lien à usage unique vers la page `/lyvre` (`aiffel/app/lyvre_routes.py`), où il colle une clé
  `lyv_…` créée dans Lyvre (Configuration, puis Accès API). Adresse en HTTPS sous
  `AIFFEL_LYVRE_ALLOWED_DOMAINS` (`lyvre.org` ; défaut proposé `AIFFEL_LYVRE_DEFAULT_URL`).
- `aiffel/lyvre.py` : une connexion par ferme (`connector='lyvre'`), clé chiffrée (`lyvre_api_key`),
  `scopes` = domaines lus et écrits par la clé (`read:<d>`, `write:<d>` ; migration 0008), `tenant`
  = nom de la structure. Clé refusée (401) pendant un
  tour → `needs_reconnect` et message à l'exploitant.
- Outils `lyvre_<nom>` (`aiffel/tools/lyvre.py`), instantané `aiffel/connectors/lyvre/tool_schemas.json`
  (régénéré par `scripts/sync_lyvre_tools.py`, qui refuse toute écriture hors `DEPOSITS`), proposés
  aux **exploitants seulement** :
  - **lecture**, filtrée par domaine lu (`ToolSpec.domain`) ;
  - **brouillons** (F5, ADR-12) : `create_purchase_draft`, `create_entry_draft`, `create_supplier`,
    `attach_document`, si la clé écrit dans le domaine (`requires="lyvre_write"`). Lyvre ne crée que
    des brouillons « à vérifier », jamais comptabilisés. Le code fixe `idempotency_key` et
    `external_ref` (`aiffel:<id du dépôt>`) ; le brouillon créé va dans `deposits` (état `unknown` :
    Lyvre n'expose pas l'état d'un brouillon, R4) et au journal (`deposit.created`) ;
  - `lyvre_joindre_photo` envoie la photo à `POST /api/v1/agent/files` et rend un `file_token`.
  Le client refuse tout autre nom avant le réseau.
- Savoir-faire `consulter-compta` et `saisir-facture` ; évaluation `python -m tests.eval.compta`
  (10 questions et 3 factures, vrai modèle, faux Lyvre).

## Modèle d'IA par ferme

- Modèles proposés : `aiffel/providers/catalog.py`, **seulement ceux validés par le banc** (A7,
  `tests/eval/`). Sans choix, la ferme garde `AIFFEL_LLM_PROVIDER` / `AIFFEL_LLM_MODEL`.
- `aiffel/farm_llm.py` : choix rangé dans `farms.settings["llm"]` ; clé propre de la ferme dans le
  coffre (connexion `llm:<fournisseur>`, secret `api_key`), vérifiée chez le fournisseur avant
  d'être enregistrée. Sans clé de ferme, la clé de la plateforme sert, si la règle de crédit d'une
  extension l'accepte (sans extension : sans limite) ; sinon l'agent affiche le message de
  l'extension. Sans aucune clé : retour au modèle par défaut.
- `/modele` sur Telegram (boutons pour l'exploitant seulement) ; la clé se saisit sur la page
  `/cle`, ouverte par un lien à usage unique (`pairing_codes.purpose = 'llm_key'`), **jamais dans la
  conversation**.
- Consommation : chaque tour et chaque transcription produisent un `UsageEvent` (jetons, coût quand
  le fournisseur le renvoie, clé de la plateforme ou non), transmis aux extensions ; le cœur ne la
  stocke pas.

## Extensions

- `aiffel/extensions.py` : un paquet installé qui déclare l'entry point `aiffel.extensions` ajoute
  commandes Telegram, boutons (préfixe de `callback_data`), lignes d'aide et du menu `/modele`,
  routes web, outils (passés par la passerelle), règle de crédit (`CreditPolicy`), hooks de création
  de ferme et de consommation, journal des tours (`on_tool_call`, `on_turn` : un `turn_id` relie
  les appels d'outils à leur tour ; une erreur d'extension est journalisée, jamais propagée) et
  lignes du contexte volatil (`context_lines`, par ex. « Fourmy : connecté »), accueil des identités non appairées
  (`on_unpaired`), accès au répartiteur pour un canal qu'elle sert (`CoreServices.dispatch`) et
  contenu d'agent propre (`runtime_dir`, même arborescence que `runtime/` : remplace l'agent, une
  règle ou un savoir-faire du même nom). Ses tables éventuelles viennent de ses migrations
  (`aiffel.migrations`), lancées par `aiffel.db.deploy` après celles du cœur.
- Aiffel en ligne : `ekylibre-billing-client` (dépôt privé `ekylibre/ekylibre-billing`, dossier
  `client/`) est installé dans l'image par l'argument de build `AIFFEL_EXTENSIONS` ; il parle au
  service billing autonome par HTTP (`AIFFEL_BILLING_API_URL`, `AIFFEL_BILLING_API_KEY`) et n'a
  aucune table dans la base d'Aiffel. Le cœur ne doit **jamais** importer une extension
  (`tests/isolation/test_core_vs_billing.py`, bloquant).
- `extensions/` : extensions locales ; l'image n'installe que celles que nomme l'argument de build
  `AIFFEL_LOCAL_EXTENSIONS` (`aiffel-demo` pour la démo, `docker/compose.demo.yml`).
- `aiffel.testing` : fixtures pytest (base migrée, rôle applicatif, `create_farm`) pour les tests
  du cœur et des extensions.

## Conventions

- Code et identifiants en anglais ; docstrings, commentaires et documentation en français.
- Typage complet ; Pydantic v2 aux frontières (API, outils, connecteurs).
- Commits en anglais, au présent, avec un titre court.

## Outillage de développement (ECC)

L'équipe utilise le plugin ECC (https://github.com/affaan-m/ecc) dans Claude Code, avec une sélection
minimale : règles `common` et `python`, skills TDD et revue de sécurité. Il s'installe par
`/plugin marketplace add affaan-m/ecc`, puis `/plugin install ecc@ecc` ; on désactive ensuite ce qui ne sert pas.
