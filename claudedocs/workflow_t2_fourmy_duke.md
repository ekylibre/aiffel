# Workflow — T2 : connecteur Fourmy, validation dans le logiciel cible, Duke, brouillons Lyvre

> Produit par `/sc:workflow` le 2026-12-08.
> Sources :
> - `docs/architecture/t2_fourmy_duke.md` (ADR-12, ADR-13, lots F1–F6), fusionné par #46 ;
> - `docs/requirements.md` §10.
>
> Stratégie : **systématique, une PR par lot**. Chaque PR garde la CI verte (ruff, ruff format, mypy, pytest).
> Ekylibre est retiré au lot F6.
> Étape suivante : fusion de F6, puis fin du lot (image, démo, recette) ; F0 reste à envoyer.

## État

| Lot | Statut | PR |
|---|---|---|
| F0 — Demandes aux équipes Fourmy et Lyvre | ⏳ à envoyer | — |
| F1 — Connecteur Fourmy (lecture) | ✅ fusionné | #48 |
| F2 — Appairage par Fourmy, `/fourmy`, `/inviter` | ✅ fusionné | #49 |
| F3 — Dépôt direct et suivi ; retrait de `PendingAction` et de `/droits` | ✅ fusionné | #50 |
| F4 — Duke dans le cœur ; démo branchée sur le cœur | ✅ fusionné | #51 |
| F5 — Brouillons Lyvre et photo de facture | ✅ fusionné | #52 |
| F6 — Suppression d'Ekylibre ; CLAUDE.md et documentation | 🔄 en revue | `feat/f6-drop-ekylibre` |

## 0. Ordre et parallélisme

```
F0 (demandes, sans code) ─────────────────────────────┐ réponses attendues avant F3 (R3) et F6 (H1)
F1 ──┬── F2 ─────────────────────┐                     │
     └── F3 ──┬── F4 ────────────┼── F6
              └── F5 ────────────┘
```

| Lot | Dépend de | Durée | Branche |
|---|---|---|---|
| F1 | — | 1,5 j | `feat/f1-fourmy-connector` |
| F2 | F1 | 1,5 j | `feat/f2-fourmy-pairing` |
| F3 | F1 | 2 j | `feat/f3-deposits` |
| F4 | F1, F3 | 1 j | `feat/f4-duke-core` |
| F5 | F3 | 1,5 j | `feat/f5-lyvre-drafts` |
| F6 | F2, F3, F4 (F5 conseillé) | 1 j | `feat/f6-drop-ekylibre` |

Chemin critique : F1 → F3 → F4 → F6, soit 5,5 j. Avec deux personnes, F2 et F5 avancent en parallèle.

**Règle de cohabitation jusqu'à F6.** Une ferme raccordée à Fourmy n'a pas d'outils `ekylibre_*`, et une ferme Ekylibre n'a pas d'outils `fourmy_*` : le filtrage par `requires` le garantit déjà. Les tests Ekylibre restent verts jusqu'à leur suppression en F6.

---

## F0 — Demandes aux équipes Fourmy et Lyvre (sans code)

Une issue par point, dans `ekylibre/fourmy` et `ekylibre/lyvre`. Je les rédige sur demande ; rien n'est publié sans accord.

| # | Demande | Équipe | Bloque |
|---|---|---|---|
| H1 | Confirmer que seul un `owner` peut créer une clé avec « Lecture et propositions » | Fourmy | F2 (rôle de la personne qui raccorde) |
| R2 | Corriger le texte des instructions MCP (« lecture seule ») : `apps/api/src/mcp/server.ts:87` | Fourmy | — (confort du modèle) |
| R3 | `idempotency_key` ou `external_ref` sur `proposer_intervention`, et retrait par l'auteur d'une proposition en attente | Fourmy | F3 (nouvel essai sans doublon) |
| R4 | Outil d'agent pour l'état d'un brouillon (`get_draft_status`) | Lyvre | F5 (suivi des brouillons) |
| — | Fermer le point ouvert #60 « Serveur MCP pour Aiffel » (obsolète) | Fourmy | — |

**Sans réponse, on suit les parades de la conception :**
- H1 : rôle `owner` (l'hypothèse) ; F2 isole ce choix dans une constante.
- R3 : aucun nouvel essai automatique sur un dépôt.
- R4 : statut `unknown`, sans notification.

---

## F1 — Connecteur Fourmy (lecture)

**But** : le cœur lit Fourmy avec une clé par ferme. Les outils de lecture sont disponibles, mais aucun appairage ne passe encore par Fourmy : les tests créent la connexion directement.

### Étapes

1. **Client** `aiffel/connectors/fourmy/client.py`.
   - Reprendre `FourmyMcp` de `extensions/aiffel-demo/src/aiffel_demo/fourmy.py`.
   - Ajouter les exceptions `FourmyError`, `FourmyAuthError`, `FourmyUnavailable`, `FourmySuspended` et `FourmyRateLimited` (conception §4.2).
   - Ajouter `list_tools()`.
   - Ajouter la **liste fermée** : `READ_TOOLS` (instantané) ∪ dépôts. En F1, les dépôts sont vides et `proposer_intervention` est refusé avant tout accès au réseau.
   - Gérer le 429 : un seul nouvel essai, avec `Retry-After` ≤ 5 s.
   - La clé n'apparaît jamais dans les messages d'erreur ni dans les journaux.
2. **Instantané** `aiffel/connectors/fourmy/tool_schemas.json`.
   - Le régénérer contre une démo Fourmy à jour : 14 lectures, dont `plantations`, `receptions` et `chai`, plus `proposer_intervention` et `etat_propositions`, sans le paramètre `ferme`.
   - Créer `scripts/sync_fourmy_tools.py` à partir de `aiffel_demo/sync_tools.py`.
3. **Service** `aiffel/fourmy.py`, calqué sur `aiffel/lyvre.py`.
   - `CONNECTOR="fourmy"`, `SECRET_API_KEY="fourmy_api_key"`, `KEY_PREFIX="fmy_"`.
   - `connect(farm_id, user_id, base_url, key)` :
     - vérifie la clé avec `list_tools` puis `fermes` ;
     - range la clé dans le coffre ;
     - `tenant` reçoit l'identifiant de la ferme Fourmy, `scopes` les modules ouverts (déduits des outils exposés à la clé) ;
     - écrit `audit_log` `connection.created`.
   - `access(farm_id)`, `status(farm_id)`, `mark_needs_reconnect(...)`.
   - `parse_base_url` : HTTPS obligatoire ; refus des IP privées, de loopback et de lien local, après résolution DNS. Ajouter le réglage `AIFFEL_FOURMY_ALLOWED_DOMAINS` (vide = tout domaine public).
4. **Outils** `aiffel/tools/fourmy.py`.
   - `fourmy_tools()` : un `ToolSpec` par lecture, avec `requires="fourmy"` et `domain=<module>`. Les outils `fermes`, `proposer_intervention` et `etat_propositions` ne sont pas exposés en F1.
   - Le handler traduit les exceptions selon le §4.2 de la conception.
   - En cas de 401 : `ctx.fourmy_refused = True`.
5. **Contexte** `aiffel/tools/registry.py`.
   - Ajouter `FourmyLike`, ainsi que `ctx.fourmy`, `ctx.fourmy_modules` et `ctx.fourmy_refused`.
   - `has("fourmy", domain)`, comme pour Lyvre.
   - Ajouter `"fourmy"` à `Requirement`.
6. **Orchestrateur** `aiffel/orchestrator/agent.py`.
   - Ouvrir l'accès Fourmy de la ferme (`FourmyService.access`).
   - Après la réponse, `_after_fourmy_refusal` : la connexion passe `needs_reconnect`, et l'exploitant reçoit un message lui disant de changer la clé avec `/fourmy` (commande livrée en F2 ; le texte peut la citer dès F1).
   - Ajouter la ligne « Fourmy : connecté » au contexte volatil (`context_lines`), sur le modèle de Lyvre.
7. **Mémoire** `aiffel/memory.py` et l'outil `memoire_proposer_alias` (`aiffel/tools/catalog.py`).
   - La parcelle est vérifiée par `fourmy_parcelles` quand la ferme a Fourmy, par Ekylibre sinon (jusqu'à F6).
8. **Conteneur** `aiffel/app/container.py` : construire `FourmyService` et le brancher sur l'orchestrateur.
9. **Faux Fourmy** `tests/fakes.py` : `FakeFourmy`, un serveur MCP en mémoire (SDK `mcp`) avec quelques parcelles, interventions et stocks. Il simule les erreurs 401, 403 (ferme suspendue), 403 (module fermé), 422 et 429.

### Tests

- `tests/unit/test_fourmy_client.py` : liste fermée (refus sans réseau), classement des erreurs, nouvel essai unique sur 429, aucune clé dans les erreurs.
- `tests/unit/test_fourmy_tools.py` : outils filtrés par module, 401 qui donne `fourmy_refused`, source citée.
- `tests/integration/test_fourmy_connector.py` : `connect` puis `access`, clé chiffrée, RLS, `needs_reconnect`, tour complet avec le faux.
- `tests/isolation/test_farm_isolation.py` : une ferme ne lit jamais la connexion Fourmy d'une autre.

### Fin du lot

- [ ] `uv run pytest -q` vert, `mypy aiffel` strict vert.
- [ ] Une question « Qu'a-t-on semé sur le Petit champ ? » sur une ferme reliée au faux Fourmy cite `fourmy_parcelles` ou `fourmy_assolement`.
- [ ] La démo est inchangée : son extension remplace encore les outils.

---

## F2 — Appairage par Fourmy, `/fourmy`, `/inviter`

**But** : en mode libre, une personne crée sa ferme dans Aiffel avec une clé `fmy_…`, puis invite ses salariés.

### Étapes

1. **Migration** `0006_pairing_invites` :
   - `pairing_codes.farm_id uuid NULL`, référence vers `farms` ;
   - nouvel objet de code `invite`.
2. **Service d'appairage** `aiffel/pairing.py`.
   - Ajouter `complete_fourmy(code, base_url, key)` :
     - vérifie la clé (`FourmyService`), puis appelle `farm_of_instance('fourmy', url, fourmy_farm_id)` ;
     - crée ou retrouve la ferme, et ajoute la personne avec le rôle `FIRST_MEMBER_ROLE = "owner"` (constante isolée, H1) ;
     - range la clé ;
     - écrit `audit_log` `connection.paired`.
   - Sur une ferme qui existe déjà, la personne rejoint la ferme et la clé n'est remplacée que si l'ancienne est `needs_reconnect` (conception §7).
   - Ajouter `create_invite(farm_id, by_user)`, valable 48 h et à usage unique, et `accept_invite(code, identity)`, qui ajoute la personne comme `worker` et écrit `member.invited`.
   - `complete()` (Ekylibre) reste en place jusqu'à F6.
3. **Page web** `aiffel/app/web_routes.py` et `templates/connect.html`.
   - Le formulaire propose Fourmy (adresse et clé) par défaut.
   - Ekylibre reste dans un repli « ancien raccordement » jusqu'à F6.
   - CSRF, limite de débit et messages d'erreur sont repris de la page `/lyvre`.
4. **`/fourmy`** (exploitant) : `aiffel/channels/fourmy_menu.py` et `aiffel/app/fourmy_routes.py`, sur le modèle de `/lyvre`. Ils affichent l'état et envoient un lien pour changer la clé (`purpose = 'fourmy'`).
5. **`/inviter`** (exploitant) : `aiffel/channels/handlers.py` répond par le lien `https://t.me/<bot>?start=<code>`. Le nom du bot vient de `getMe`, gardé en cache.
6. **`/start <code>`** : `aiffel/channels/dispatcher.py` et `handlers.unpaired` distinguent un code d'invitation de l'appairage normal.
7. **Aide** : ajouter `/fourmy` et `/inviter`. `/start` devient « relier ou reconnecter votre ferme ».

### Tests

- `tests/integration/test_fourmy_pairing.py`. Il couvre :
  - la création d'une ferme ;
  - le cas où une deuxième personne rejoint la même ferme Fourmy ;
  - une clé sans `proposer_intervention` (avertissement) ;
  - une clé refusée ;
  - les URL privées ou en HTTP refusées ;
  - un code utilisé deux fois ;
  - l'invitation : salarié ajouté avec le rôle `worker`, invitation expirée, invitation refusée à un salarié.
- `tests/integration/test_telegram_flow.py` : de `/start <invite>` jusqu'à la première question.

### Fin du lot

- [ ] Parcours complet sur le faux Fourmy : `/start`, la page, la ferme créée, `/inviter`, l'arrivée du salarié.
- [ ] Aucune clé ni aucun `chat_id` en clair dans les journaux (`tests/unit/test_logging.py`).

---

## F3 — Dépôt direct et suivi ; retrait de `PendingAction` et de `/droits`

**But** : appliquer l'ADR-12. Duke dépose ses propositions dans Fourmy, Aiffel les suit, et il n'y a plus de validation dans Aiffel.

> **Ordre interne** :
> 1. livrer le nouveau chemin : étapes 1 à 5 et leurs tests ;
> 2. retirer l'ancien : étapes 6 à 8, dans la même PR.
>
> L'outil `ekylibre_proposer_intervention` disparaît **ici**. Les fermes Ekylibre gardent la lecture jusqu'à F6, mais ne peuvent plus rien proposer, ce qui est voulu (F-ECR-8 : Ekylibre n'a pas de file de validation).

### Étapes

1. **Liste fermée** `aiffel/tools/deposits.py` : `DEPOSITS` (conception §5.2). `FourmyMcp` et, en F5, `LyvreClient` l'utilisent.
2. **Passerelle** `aiffel/tools/registry.py`.
   - Ajouter `ToolSpec.deposit: tuple[str, str] | None`.
   - Dans `ToolGateway.__init__`, lever une erreur de configuration si un outil `access="propose"` n'a pas de `deposit` présent dans `DEPOSITS`. La règle vaut aussi pour les outils d'extension.
3. **Table** : la migration `0007_deposits` crée `deposits`, avec la RLS et les droits du §6.1, et **supprime** `pending_actions` et `memberships.can_validate`. Mettre à jour le modèle `Deposit` et `aiffel/db/models.py` en conséquence.
4. **Outil** `fourmy_proposer_intervention` (`aiffel/tools/fourmy.py`).
   - L'auteur est inscrit dans `message` par le code.
   - Le dépôt est enregistré dans `deposits` avec un `summary` généré par le code, puis `audit_log` reçoit `deposit.created`.
   - La sortie donne la référence, les contrôles et l'état « en attente ».
   - Aucun nouvel essai automatique (R3).
   - Ajouter aussi `fourmy_etat_propositions` en lecture.
5. **Suivi** `aiffel/deposits.py`.
   - `DepositTracker.run()` est déclaré comme `Periodic("deposits", every=15 min)` dans `aiffel/worker.py`.
   - Requête `FOR UPDATE SKIP LOCKED` par ferme, un appel `etat_propositions` par ferme.
   - Quand un état change, l'auteur reçoit un message Telegram (`OutboundMessage`) généré par le code ; le commentaire du responsable est marqué comme donnée.
   - Les fermes avec `fourmy_refused` ou suspendues sont sautées.
6. **Retrait du code** :
   - `aiffel/actions/` (`service.py`, `mapping.py`, `checks.py`) et `aiffel/rights.py` ;
   - dans `handlers.py` : `/droits`, `_rights_menu`, `_rights_callback` et les callbacks `act:*` et `rights:*` ;
   - dans `ToolContext` : `actions` et `proposals` ;
   - dans le conteneur : `ActionService` et `RightsService` ;
   - l'outil `ekylibre_proposer_intervention` de `catalog.py`.
7. **Démo** :
   - `extensions/aiffel-demo/src/aiffel_demo/load.py` : purger `Deposit` au lieu de `PendingAction` ;
   - `tests/test_visitors_web.py` : supprimer l'assertion sur `can_validate` ;
   - l'outil `fourmy_proposer_intervention` de l'extension déclare `deposit=("fourmy", "proposer_intervention")` (il disparaît en F4).
8. **Règle d'agent** `runtime/rules/05-ecriture.md` : réécrite d'après le §5.1 de la conception. Duke dépose quand la demande est complète et pose une question s'il doit deviner ; il dit « proposée », jamais « enregistrée ».

### Tests

| Test | Remplace |
|---|---|
| `tests/isolation/test_deposits_only.py` (**bloquant**) : analyse AST, aucun appel à `FourmyMcp.call` ni à `LyvreClient.call` avec un nom littéral hors lecture ∪ `DEPOSITS` ; la passerelle refuse un `propose` sans dépôt listé | `test_validated_writes.py::test_no_code_path_from_the_agent_to_an_ekylibre_write` |
| `tests/integration/test_deposits.py` : dépôt, audit, auteur dans `message`, suivi accepté ou refusé, un seul message avec deux workers concurrents, ferme suspendue sautée | `test_validated_writes.py`, `test_validation_rights.py`, `tests/unit/test_actions.py` |
| `tests/isolation/test_farm_isolation.py` : `deposits` sous RLS | — |
| `tests/integration/test_migrations.py` : 0007 s'applique et revient en arrière (schéma) | — |

**Avant de les supprimer**, lister dans la PR les tests retirés et le test qui reprend chacun.

### Fin du lot

- [ ] Il n'y a plus de `PendingAction`, `can_validate`, `act:` ni `rights:` dans `aiffel/` (`grep` vide).
- [ ] UC-1 sur le faux Fourmy : vocal, proposition déposée, contrôles affichés, acceptation simulée, puis notification.
- [ ] Les tests bloquants sont verts.

---

## F4 — Duke dans le cœur ; la démo branchée sur le cœur

**But** : Duke devient l'agent par défaut, et la démo n'a plus son propre client Fourmy.

### Étapes

1. `runtime/agents/assistant/AGENT.md` : la persona Duke 🦉 générique, sans nom de ferme ni date (partie stable du prompt), écrite d'après la version de la démo.
2. **Savoir-faire**.
   - `runtime/skills/enregistrer-intervention` et `consulter-donnees` passent aux outils `fourmy_*`, en reprenant le texte de la démo.
   - Ajouter `verifier-conformite` (repris de la démo).
   - Dans `rechercher-produit-phyto` et `diagnostiquer-photo`, remplacer les mentions d'Ekylibre.
3. `runtime/rules/01-sources.md` : Fourmy devient la source de la ferme.
4. **Textes du bot** (`handlers.py`, `dispatcher.py`, aide, accueil) : « Duke, l'assistant Aiffel de votre ferme ».
5. **Extension de démo**.
   - Supprimer `fourmy.py`, `fourmy_tools.json`, `sync_tools.py`, les savoir-faire en double et `05-ecriture.md`.
   - Garder `AGENT.md` (ferme fictive), `06-demo.md` et `lyvre.py`.
   - `load.py` appelle `FourmyService.connect(settings.demo_fourmy_url, settings.fourmy_demo_api_key)` pour la ferme de démo.
   - Le contrôle « ferme de démo seulement » passe à la RLS et à la connexion. Il n'y a plus de contrôle dans le handler.
6. **Golden** : `tests/eval/golden.py` et `run_golden.py` passent de l'Ekylibre factice au faux Fourmy, en reprenant les cas de `aiffel_demo/golden.yaml`.

### Tests

- `extensions/aiffel-demo/tests/` : `test_fourmy.py` est supprimé, et `test_persona.py` et `test_load.py` sont adaptés (connexion créée par `load`).
- `tests/unit/test_eval_golden.py` : adapté.
- **Golden réel** (vrai modèle) sur le faux Fourmy, avec `python -m tests.eval.run_golden`. Le score doit être **≥ celui de la démo (21/21)** sur les cas repris.

### Fin du lot

- [ ] La démo locale (`docker/compose.demo.yml`) répond avec le connecteur du cœur.
- [ ] Les 13 cas de la recette de la démo restent verts.

---

## F5 — Brouillons Lyvre et photo de facture

**But** : F-CON-17. Duke saisit un achat à partir d'une photo de facture, sous forme de brouillon validé dans Lyvre.

### Étapes

1. **Instantané**.
   - `scripts/sync_lyvre_tools.py` garde les outils marqués `draft` présents dans `DEPOSITS` et rejette toute autre écriture.
   - Régénérer `aiffel/connectors/lyvre/tool_schemas.json` contre Lyvre à jour : mettre d'abord à jour le dépôt local `lyvre`, qui a 8 commits de retard.
2. **Client** `aiffel/connectors/lyvre/client.py`.
   - Liste fermée = `READ_TOOLS` ∪ dépôts Lyvre.
   - Ajouter `upload_file(bytes, filename, mime)` vers `POST /api/v1/agent/files`.
   - `account()` relève les domaines lus **et écrits**.
3. **Données**.
   - `connections.scopes` prend la forme `read:<d>` et `write:<d>`.
   - Une migration de données convertit les connexions Lyvre existantes (`<d>` devient `read:<d>`).
   - Dans `ToolContext`, ajouter `lyvre_write_domains`.
4. **Outils** `aiffel/tools/lyvre.py`.
   - Les 4 brouillons : `access="propose"`, `deposit=("lyvre", …)`, rôle owner, domaine ouvert en écriture.
   - `idempotency_key` et `external_ref` (`aiffel:<deposit_id>`) sont fixés par le code.
   - Chaque brouillon crée une ligne `deposits` (`connector='lyvre'`) et une entrée d'audit.
   - `lyvre_joindre_photo` : prend `ctx.photos[0]` (en mémoire, 10 Mo au plus), le dépose, puis renvoie un `file_token`. Son exigence est `lyvre` + photo.
5. **Photos** : une photo avec légende arrive déjà dans `ToolContext.photos`. Le modèle choisit Pl@ntNet ou Lyvre selon la légende, et le savoir-faire l'y aide.
6. **Savoir-faire** `runtime/skills/saisir-facture` : photo, pièce jointe, brouillon d'achat, « brouillon à vérifier dans Lyvre ». Mettre aussi à jour `consulter-compta` (lecture seule ≠ brouillons).
7. **Évaluation** `tests/eval/compta.py` : 3 cas de facture sur le faux Lyvre. L'appel doit être `lyvre_joindre_photo` puis `lyvre_create_purchase_draft`, sans aucune affirmation de comptabilisation.

### Tests

- `tests/unit/test_lyvre_tools.py::test_lyvre_tools_read_or_draft` (**bloquant**, remplace `test_no_lyvre_write_tool`) : la liste est exactement lecture ∪ brouillons de `DEPOSITS`.
- `tests/unit/test_lyvre_client.py` : écriture hors liste refusée sans réseau, envoi du fichier, `scopes` read et write.
- `tests/integration/test_lyvre_connector.py` : migration des `scopes`, brouillon avec dépôt et audit, salarié refusé, clé en lecture seule qui n'a aucun outil de brouillon.
- Démo : sa clé d'expert-comptable n'expose aucun brouillon. C'est vérifié par un test de l'extension.

### Fin du lot

- [ ] Essai manuel sur `lyvre.org` avec une vraie clé d'un utilisateur qui a le droit d'écrire. Ce point reste ouvert depuis T4.

---

## F6 — Suppression d'Ekylibre ; CLAUDE.md et documentation

**But** : zéro ligne d'Ekylibre dans le cœur (indicateur de l'ADR-10).

### Étapes

1. **Code à supprimer** :
   - `aiffel/connectors/ekylibre/` ;
   - les outils `ekylibre_*` de `aiffel/tools/catalog.py`, ainsi que `EKYLIBRE*` ;
   - dans `ToolContext` : `ekylibre` et `ekylibre_refused` ;
   - `FarmContextService.ekylibre` et `EkylibreAccess` ;
   - dans `pairing.py` : `complete()` (Ekylibre) et `DEFAULT_SOURCES` Ekylibre ;
   - le repli Ekylibre de `connect.html` ;
   - le réglage `settings.py` pour les instances Ekylibre ;
   - les variables Ekylibre de `docker/compose.*.yml`.
2. **Tests à supprimer ou adapter** :
   - `tests/unit/test_ekylibre_connector.py` ;
   - le faux Ekylibre de `tests/fakes.py` ;
   - `tests/eval/snapshot_procedures.py` ;
   - la partie Ekylibre de `test_pairing.py`, `test_orchestrator.py`, `test_farm_memory.py`, `test_agent_tools.py`, `test_extensions.py`, `test_anthropic_provider.py`, `test_openrouter.py` et `test_core_vs_billing.py`.
3. **Contrôle** : `grep -ri ekylibre aiffel runtime` ne doit laisser que les mentions légitimes : « Ekylibre SAS », `id.ekylibre.farm`, les domaines et `ekylibre-billing`. Ajouter un test d'isolation **non bloquant** qui liste les mentions restantes.
4. **CLAUDE.md** :
   - règle 1, réécrite selon l'ADR-12 ;
   - règle 5, Ekylibre `DELETE /tokens`, supprimée ;
   - règle 6, qui reçoit `test_deposits_only` et `test_lyvre_tools_read_or_draft` ;
   - sections « Agent (A4) », « Mémoire », « Comptabilité » et « Organisation » ;
   - le paragraphe du pivot (T2 livré).
5. **Documentation** :
   - `README.md` ;
   - `docs/ops/install-libre.md` (T3-6 : raccordement à Fourmy et à Lyvre, `/inviter`) ;
   - `docs/ops/demo.md` ;
   - `claudedocs/workflow_pivot_fourmy_billing.md` (T2 ✅) ;
   - le tableau d'état de ce document.
6. **T3-4** : `tests/integration/test_libre_e2e.py`. Le parcours du mode libre se fait contre le faux Fourmy, sans billing.

### Fin du lot

- [ ] Indicateurs de l'ADR-10 : 0 dépendance au code Ekylibre dans le cœur ; tests bloquants `isolation`, `deposits_only`, `lyvre read_or_draft` et `core_vs_billing` verts.
- [ ] Image `ghcr.io/ekylibre/aiffel:main` reconstruite. La démo Eyona est redéployée (image, puis stack) et la recette donne 13/13.

---

## Points de contrôle communs à chaque PR

1. `uv run ruff check . && uv run ruff format --check . && uv run mypy aiffel && uv run pytest -q`. Ruff met aussi en forme les blocs Python des fichiers `.md`.
2. Revue de sécurité (skill ECC) pour F1, F2, F3 et F5, qui touchent au coffre, au SSRF, aux écritures et aux fichiers.
3. Aucun secret, `farm_id`, contenu utilisateur ni `chat_id` dans les journaux ou le prompt (règles 2 et 4).
4. Migrations : passer `alembic upgrade head` puis `downgrade -1` sur la base locale (`docker compose -f docker/compose.dev.yml up -d db`).
5. Mettre à jour le tableau « État » de ce document dans la PR du lot.
