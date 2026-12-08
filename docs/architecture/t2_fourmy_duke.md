# Conception T2 : connecteur Fourmy, validation dans le logiciel cible, Duke, brouillons Lyvre

> Produit par `/sc:design` le 2026-12-08.
> Entrées :
> - `docs/requirements.md` §10, avec les décisions Q17 à Q20 du 2026-12-08 ;
> - `claudedocs/point_avancement_2026-12-08.md` ;
> - `fourmy/docs/acces-externes.md` ;
> - `lyvre/doc/api_mcp.md`.
>
> Ce document **supersède l'ADR-04** (validation hors modèle par bouton), la partie Ekylibre de l'ADR-07
> et l'ébauche de contrat Fourmy de `pivot_fourmy_billing.md` §4.1.
> L'identité commune (Keycloak) et le provisioning v1 (F-ID, F-PRV) feront l'objet d'une tranche
> suivante, et le numéro ADR-11 leur est réservé (Q23).
> Étape suivante : `/sc:workflow` sur les lots du §11, puis `/sc:implement`.

## 1. Périmètre

| Dans T2 | Hors T2 |
|---|---|
| Connecteur Fourmy (MCP, clé `fmy_…` par ferme), 14 lectures + proposition + suivi | OAuth Fourmy (écarté, Q20) |
| Appairage en mode libre par Fourmy, invitation des salariés | OIDC Keycloak et provisioning v1 (tranche « plateforme ») |
| Dépôt direct des propositions ; retrait de `PendingAction`, du bouton Valider et de `/droits` | Événements Fourmy en push (outbox non exposée) |
| Suivi des propositions et notification de l'auteur | MCP de diagnostic d'Aiffel (F-PLT-1, Q22) |
| Brouillons Lyvre (4 outils + pièce jointe) | Lien automatique Fourmy → Lyvre (F-CON-18) |
| Duke, agent du cœur ; la démo se branche sur le connecteur du cœur | Staging d'Aiffel (F-ENV-2) |
| Suppression du connecteur Ekylibre | |

## 2. Décisions d'architecture

### ADR-12 — La validation se fait dans le logiciel cible (supersède ADR-04)

**Contexte.** Fourmy et Lyvre ont chacun une file de validation :
- Fourmy : « À valider », où seul un `owner` accepte, corrige ou refuse ;
- Lyvre : brouillons « à vérifier », marqués du badge Aiffel.

Garder en plus le bouton Valider d'Aiffel imposait deux validations pour une seule écriture.

**Décision.**
1. Un outil `access="propose"` **dépose** directement une proposition ou un brouillon dans le logiciel cible. Aiffel n'a plus de validation à lui : ni `PendingAction`, ni bouton, ni `/droits`.
2. Le dépôt n'est possible que vers une **liste fermée** de points d'entrée (`aiffel/tools/deposits.py`, §5.2). `access="write"` reste refusé par la passerelle. Un connecteur sans file de validation n'a pas d'outil `propose` (F-ECR-8).
3. Chaque dépôt est journalisé dans `audit_log` et suivi jusqu'à sa décision (§6).

**Conséquences.**
- La règle non négociable n° 1 devient : « Aiffel n'écrit jamais en définitif dans un logiciel tiers. Il ne dépose que des propositions ou des brouillons, validés par un humain **dans ce logiciel** (ADR-12). »
- La garantie ne repose plus sur un callback déterministe d'Aiffel, mais sur le contrat du logiciel cible. Un test de contrat vérifie que le point d'entrée appelé est bien un dépôt (§10).
- L'exploitant qui propose lui-même doit accepter dans Fourmy. C'est une friction acceptée ; une API d'acceptation dans Fourmy pourrait la lever plus tard (option c de Q17).

### ADR-13 — Accès à Fourmy par une clé par ferme ; Aiffel porte les rôles

**Contexte.** Q20 écarte l'OAuth par utilisateur. Une clé `fmy_…` n'ouvre qu'une ferme. Elle est créée dans *Ma ferme → Accès externes*, et les responsables reçoivent un e-mail à la création d'un accès en écriture.

**Décision.**
- Une **connexion `fourmy` par ferme** (`connections.connector='fourmy'`), avec la clé chiffrée (`fourmy_api_key`). `tenant` porte l'identifiant de la ferme Fourmy et `scopes` les modules ouverts.
- **Mode libre** : la personne qui raccorde la ferme avec une clé valide devient `owner` dans Aiffel. Les salariés rejoignent la ferme **sur invitation** de l'exploitant (`/inviter`) et y ont le rôle `worker`.
- **Mode hébergé** (tranche plateforme) : la clé arrive par le provisioning (F-PRV-3) et les personnes par OIDC. `FourmyService.connect` sert aux deux modes.
- Les rôles d'Aiffel filtrent les outils comme aujourd'hui. Chaque proposition porte le **nom de son auteur**, injecté par le code dans le champ `message` de Fourmy et jamais par le modèle.

**Hypothèse H1 (à vérifier avec l'équipe Fourmy).** Seul un `owner` peut créer une clé avec droit de proposition ; c'est ce qui justifie le rôle `owner` donné à la personne qui raccorde la ferme. Si H1 est fausse, la première personne reçoit `worker`, et `/inviter` sert aussi à nommer un exploitant.

## 3. Vue d'ensemble

```mermaid
flowchart LR
  TG[Telegram] --> D[Dispatcher / Handlers]
  D --> O[Orchestrateur<br/>Duke]
  O --> G[ToolGateway<br/>rôles · requires · liste des dépôts]
  G --> FT[tools/fourmy.py]
  G --> LT[tools/lyvre.py]
  G --> X[Lexicon · Pl@ntNet · calc · mémoire]
  FT --> FS[FourmyService<br/>coffre · connexion]
  FS --> FC[connectors/fourmy<br/>FourmyMcp]
  FC -->|MCP /mcp, x-api-key fmy_| F[(Fourmy)]
  LT --> LC[connectors/lyvre<br/>LyvreClient]
  LC -->|REST agent tools, Bearer lyv_| L[(Lyvre)]
  FT & LT --> DP[deposits<br/>table + audit]
  W[Worker : suivi des dépôts] --> DP
  W --> FC
  W -->|notification| TG
```

## 4. Connecteur Fourmy

### 4.1 Modules

| Fichier | Rôle | Origine |
|---|---|---|
| `aiffel/connectors/fourmy/client.py` | `FourmyMcp` : `call(name, args)`, `list_tools()`, erreurs typées | repris de `aiffel_demo/fourmy.py`, durci |
| `aiffel/connectors/fourmy/tool_schemas.json` | schémas figés, **sans le paramètre `ferme`** (une clé = une ferme) | repris de `aiffel_demo/fourmy_tools.json` |
| `scripts/sync_fourmy_tools.py` | régénère l'instantané contre une démo Fourmy | repris de `aiffel_demo/sync_tools.py` |
| `aiffel/fourmy.py` | `FourmyService` : `connect`, `access`, `mark_needs_reconnect`, `status` | calqué sur `aiffel/lyvre.py` |
| `aiffel/tools/fourmy.py` | `fourmy_tools()` : un `ToolSpec` par outil, handlers lecture et dépôt | nouveau |
| `aiffel/app/fourmy_routes.py` + `templates/fourmy.html` | page de raccordement (adresse + clé) | calqué sur `/lyvre` |

### 4.2 Erreurs (F-CON-14)

`FourmyMcp` classe les réponses de Fourmy :

| Fourmy | Exception | Effet |
|---|---|---|
| Transport, 5xx | `FourmyUnavailable` | `ToolFailure("Fourmy injoignable…")` ; le tour continue (NF-FIA) |
| 401, clé révoquée ou expirée | `FourmyAuthError` | `ctx.fourmy_refused = True`, connexion `needs_reconnect`, message de reconnexion à l'exploitant après la réponse (même mécanique que Lyvre) |
| 403, ferme suspendue | `FourmySuspended` | `ToolFailure` avec un message d'abonnement, sans détail technique |
| 403, module non ouvert à la clé | `FourmyError` | message de Fourmy transmis au modèle (« Cet accès n'ouvre pas le module Stocks ») |
| 422 | `FourmyError` | message transmis au modèle, qui reformule ou demande une précision |
| 429 | `FourmyRateLimited` | un seul nouvel essai après `Retry-After` (≤ 5 s), sinon `ToolFailure` |

**Pagination.** Les outils de lecture renvoient un curseur. Le modèle le repasse s'il a besoin de la suite ; le handler n'agrège pas, pour éviter de lancer 10 appels sans le dire.

### 4.3 Outils exposés

- **14 lectures** (`access="read"`, `requires="fourmy"`) : les noms de l'instantané préfixés par `fourmy_`. L'instantané de la démo n'en a que 11 : `plantations`, `receptions` et `chai` (vigne, livrés le 06/12) viennent avec la resynchronisation. L'outil `fermes` n'est pas exposé, puisqu'une clé ouvre une seule ferme : il ne sert qu'au raccordement. Un outil est masqué si `scopes` montre que la clé n'ouvre pas son module.
- **`fourmy_proposer_intervention`** (`access="propose"`, rôles owner et worker) : voir §5.
- **`fourmy_etat_propositions`** (lecture) : suivi à la demande ; le suivi automatique est au §6.

Ce n'est plus le modèle qui choisit la ferme. Le `ToolContext` porte un `fourmy: FourmyLike | None` à la place d'`ekylibre`, et `ctx.has("fourmy")` remplace `ctx.has("ekylibre")`.

## 5. Dépôt direct (ADR-12)

### 5.1 Handler de `fourmy_proposer_intervention`

```
handler(ctx, args):
  1. refuser si ctx.fourmy est None, si la clé a été refusée, ou si la ferme est suspendue
  2. args["message"] = f"Proposé par {ctx.user_display_name} via Aiffel"
     (le texte du modèle éventuel est ajouté après, tronqué ; l'auteur est fixé par le code)
  3. réponse = await ctx.fourmy.call("proposer_intervention", args)   # via DEPOSITS
  4. enregistrer un dépôt (table deposits) + audit_log "deposit.created"
  5. renvoyer ToolOutput(réponse, "Fourmy (proposition n° …)") :
     référence, contrôles (feux), état « en attente »
```

**Règle d'agent** (`runtime/rules/05-ecriture.md`, réécrite à partir de la version de la démo) :
- Duke dépose **dès que la description est complète et sans ambiguïté**. S'il a dû deviner la parcelle, le produit, la dose ou la date, il pose la question **avant** de déposer.
- Après le dépôt, il annonce « proposée, en attente de la décision du responsable » et cite d'abord les contrôles au rouge, puis la référence.
- Il ne dit jamais « enregistrée ».
- Pour corriger, il dépose une nouvelle proposition et le signale. L'ancienne sera refusée ou corrigée dans Fourmy. Pas d'annulation par l'API : à demander à Fourmy, voir R3.

### 5.2 Liste fermée des dépôts

`aiffel/tools/deposits.py` :

```python
DEPOSITS: Final = frozenset(
    {
        ("fourmy", "proposer_intervention"),
        ("lyvre", "create_purchase_draft"),
        ("lyvre", "create_entry_draft"),
        ("lyvre", "create_supplier"),
        ("lyvre", "attach_document"),
        ("lyvre", "upload_file"),  # POST /api/v1/agent/files (pièce jointe d'un brouillon)
    }
)
```

Le contrôle se fait à deux endroits :
- **dans chaque client** : `FourmyMcp.call` refuse tout outil qui n'est ni dans l'instantané de lecture ni dans `DEPOSITS`, et `LyvreClient.call` fait de même. Le refus a lieu avant tout accès au réseau.
- **dans la passerelle** : un `ToolSpec` en `propose` doit déclarer `deposit=("fourmy", "proposer_intervention")`, un couple présent dans `DEPOSITS`. Sinon la passerelle refuse l'outil au démarrage (erreur de configuration), y compris pour un outil d'extension.

## 6. Suivi des dépôts

### 6.1 Modèle de données (migration `0006_deposits`)

```
deposits
  id            uuid PK
  farm_id       uuid FK farms (RLS)
  user_id       uuid FK users          -- auteur, notifié des changements
  connector     varchar(20)            -- fourmy | lyvre
  kind          varchar(50)            -- intervention | purchase_draft | entry_draft | supplier | document
  external_ref  varchar(100)           -- id de la proposition ou du brouillon dans le logiciel cible
  summary       text                   -- une ligne générée par le code (type, parcelles, date), sans contenu libre
  status        varchar(20)            -- pending | accepted | corrected | refused | expired | unknown
  created_at, checked_at, notified_at, closed_at  timestamptz
  UNIQUE (farm_id, connector, external_ref)
```

- RLS par `farm_id`, comme les autres tables de ferme. L'application a `INSERT`, `SELECT` et `UPDATE (status, checked_at, notified_at, closed_at)`.
- La même migration **supprime** `pending_actions` et `memberships.can_validate`. Elle n'est pas réversible pour les données : aucune ferme réelle n'en a (décision du pivot). L'historique reste dans `audit_log`.

### 6.2 Tâche de suivi (worker)

- Toutes les **15 minutes**, pour chaque ferme qui a des dépôts Fourmy `pending` de moins de 90 jours, un seul appel `etat_propositions` est fait avec la clé de la ferme. Les états sont rapprochés par `external_ref`.
- Quand l'état change, l'auteur reçoit un message Telegram généré par le code, par exemple : « ✅ Votre proposition *Semis — Petit champ — 12/03* a été acceptée dans Fourmy. » Les états `corrected` et `refused` reprennent le commentaire du responsable s'il y en a un, marqué comme donnée.
- Les brouillons Lyvre sont suivis de la même façon si l'API d'agent expose leur état ; sinon `status=unknown`, sans notification (point R4).
- Le verrou repose sur `SELECT … FOR UPDATE SKIP LOCKED`, comme la file entrante : plusieurs workers ne notifient jamais deux fois. L'appel est sauté si `fourmy_refused` ou si la ferme est suspendue.
- Remplacement prévu : quand Fourmy exposera ses événements (outbox CloudEvents, F-PLT-2), un webhook remplacera le sondage.

## 7. Appairage en mode libre (remplace l'appairage Ekylibre)

```mermaid
sequenceDiagram
  actor E as Exploitant
  participant T as Telegram (Duke)
  participant W as Page /connect
  participant A as Aiffel
  participant F as Fourmy
  E->>T: /start
  T->>E: lien à usage unique (purpose pair)
  E->>W: adresse Fourmy + clé fmy_…
  W->>A: PairingService.complete_fourmy(code, url, clé)
  A->>F: list_tools + fermes (clé)
  F-->>A: ferme (id, nom), modules ouverts
  A->>A: farm_of_instance('fourmy', url, id) → crée ou retrouve la ferme ;<br/>personne = owner ; clé chiffrée ; audit connection.paired
  A-->>T: « GAEC … raccordé. Duke est prêt. »
  E->>T: /inviter
  T->>E: lien t.me/<bot>?start=<code invite> (48 h, usage unique)
  Note over E: transmis au salarié
  actor S as Salarié
  S->>T: /start <code invite>
  A->>A: membership worker sur la ferme ; audit member.invited
```

Règles :
- L'adresse est en HTTPS. En mode libre, toute adresse publique est acceptée, sauf les plages privées (protection SSRF, comme pour Lyvre). `AIFFEL_FOURMY_ALLOWED_DOMAINS` peut restreindre la liste ; en mode hébergé, elle est limitée à `fourmy.org` et `ekylibre.farm`.
- La clé doit ouvrir au moins le module `parcels` en lecture. Si `proposer_intervention` est absent des outils exposés à la clé, la page avertit : « Cette clé ne permet pas de proposer d'interventions : Duke répondra aux questions mais ne pourra rien proposer. »
- Une ferme déjà raccordée : la personne qui présente une clé valide de la même ferme Fourmy la rejoint comme `owner` (H1). La clé enregistrée n'est remplacée que si l'ancienne est `needs_reconnect`.
- `/fourmy` (exploitant) renvoie un lien vers la page de raccordement pour changer la clé, sur le modèle de `/lyvre`.
- `/inviter` et le code d'invitation passent par `pairing_codes` avec `purpose = 'invite'` (48 h, 5 tentatives). Le `farm_id` est rangé dans une nouvelle colonne nullable `pairing_codes.farm_id`.

## 8. Brouillons Lyvre (F-CON-17)

- **Instantané** : `connectors/lyvre/tool_schemas.json` contient désormais les 4 outils de brouillon, marqués `"draft": true`. `scripts/sync_lyvre_tools.py` les garde. Les outils d'écriture **non** listés dans `DEPOSITS` sont rejetés à la synchronisation.
- **Outils** : `lyvre_create_purchase_draft`, `lyvre_create_entry_draft`, `lyvre_create_supplier` et `lyvre_attach_document`.
  - `access="propose"`, rôle owner, `requires="lyvre"`.
  - Le domaine doit être ouvert **en écriture** par la clé. Pour cela, `scopes` passe de « domaines lus » à `read:<d>` et `write:<d>`, relevés par `account()` au raccordement.
- **Pièce jointe** : outil `lyvre_joindre_photo`, sans argument de contenu.
  - Le handler prend `ctx.photos[0]`, l'envoie à `POST /api/v1/agent/files` et renvoie au modèle un `file_token`, puis le modèle appelle `create_purchase_draft` avec ce jeton.
  - **Le modèle ne voit jamais l'image** (même principe que Pl@ntNet). Les octets restent en mémoire, à 10 Mo au plus.
- **Idempotence** : le handler fixe `idempotency_key = sha256(turn_id, outil, arguments)` et `external_ref = aiffel:<deposit_id>` avant l'appel. Un nouvel essai ne crée pas de doublon.
- **Savoir-faire** : `runtime/skills/saisir-facture` (photo de facture → pièce + brouillon d'achat). Duke dit « brouillon à vérifier dans Lyvre » et ne promet jamais une comptabilisation.
- La démo garde une clé Lyvre d'expert-comptable, en lecture seule : les outils de brouillon y sont absents faute de domaine ouvert en écriture. Aucun cas particulier n'est nécessaire.

## 9. Duke, agent du cœur

- `runtime/agents/assistant/AGENT.md` devient la **persona Duke 🦉** générique : l'assistant de *votre* ferme, qui lit Fourmy, Lyvre et Lexicon et dépose des propositions. Le nom de la ferme vient de la partie volatile du prompt, jamais de la partie stable.
- L'extension `aiffel-demo` ne remplace plus que ce qui lui est propre :
  - la persona « ferme fictive, visiteurs, RGPD » (`AGENT.md`) et la règle `06-demo.md` ;
  - les outils Lyvre de démonstration, ouverts à tous les rôles.
  Elle supprime `fourmy.py`, `fourmy_tools.json`, `sync_tools.py` et ses copies des savoir-faire et de `05-ecriture.md`.
- **Démo branchée sur le cœur.** `aiffel_demo load` crée la connexion `fourmy` de la ferme de démonstration avec `FourmyService.connect(demo_url, FOURMY_DEMO_API_KEY)`. Le connecteur du cœur sert donc aussi la démo.
- **Textes du bot** : l'aide et l'accueil présentent « Duke, l'assistant Aiffel de votre ferme ». Le produit reste Aiffel. Le nom d'utilisateur Telegram du bot reste propre à chaque instance.
- **Savoir-faire** `enregistrer-intervention` et `consulter-donnees` : réécrits sur les outils `fourmy_*`, à partir des versions de la démo, qui ont déjà passé le golden 21/21.

## 10. Tests

| Test | Type | Remplace |
|---|---|---|
| `tests/isolation/test_deposits_only.py` : analyse statique, aucun chemin vers un appel Fourmy ou Lyvre hors lecture ∪ `DEPOSITS` ; tout `ToolSpec` `propose` déclare un dépôt listé | **bloquant** | `test_no_code_path_from_the_agent_to_an_ekylibre_write` |
| `tests/unit/test_lyvre_tools.py::test_lyvre_tools_read_or_draft` : la liste des outils Lyvre est exactement lecture ∪ brouillons | **bloquant** | `test_no_lyvre_write_tool` |
| `tests/unit/test_fourmy_client.py` : liste fermée côté client, classement des erreurs (401, 403 suspendue, 422, 429) | unitaire | `test_ekylibre_connector.py` |
| `tests/integration/test_fourmy_pairing.py` : raccordement, rejointe d'une ferme existante, invitation d'un salarié, clé sans proposition | intégration | `test_pairing.py` (partie Ekylibre) |
| `tests/integration/test_deposits.py` : dépôt, audit, suivi (accepté, refusé), un seul message même avec deux workers, RLS | intégration | `test_validated_writes.py`, `test_validation_rights.py` |
| `tests/isolation/test_farm_isolation.py` : étendu à `deposits` | **bloquant** | — |
| Faux Fourmy MCP (`tests/fakes.py`) servi par le SDK `mcp` en mémoire | outil de test | faux Ekylibre |
| Golden `tests/eval` : cas UC-1 réécrits sur Fourmy (repris du golden de la démo), cas « facture » sur faux Lyvre | évaluation | cas Ekylibre |
| T3-4 : E2E du mode libre contre le faux Fourmy | intégration | — |

## 11. Lots de réalisation (pour `/sc:workflow`)

> Plan détaillé : [`../../claudedocs/workflow_t2_fourmy_duke.md`](../../claudedocs/workflow_t2_fourmy_duke.md).

| Lot | Contenu | Dépend de | Durée |
|---|---|---|---|
| **F1** | Connecteur Fourmy dans le cœur (client, instantané, service, outils de lecture, faux MCP) ; `ToolContext.fourmy` | — | 1,5 j |
| **F2** | Appairage par Fourmy (page `/connect` réécrite, `/fourmy`, `/inviter`, `pairing_codes.farm_id`) | F1 | 1,5 j |
| **F3** | Dépôt direct : `DEPOSITS`, `fourmy_proposer_intervention`, table `deposits`, migration 0006, suivi par le worker ; retrait de `actions/`, `rights.py`, `/droits` et des callbacks `act:`/`rights:` ; tests bloquants réécrits | F1 | 2 j |
| **F4** | Duke dans le cœur (persona, règles, savoir-faire), démo branchée sur le connecteur du cœur, golden | F1, F3 | 1 j |
| **F5** | Brouillons Lyvre (instantané, `scopes` read/write, outils, `lyvre_joindre_photo`, savoir-faire `saisir-facture`) | F3 | 1,5 j |
| **F6** | Suppression d'Ekylibre (connecteur, outils, `farm_context.ekylibre`, appairage, tests) ; CLAUDE.md (règles 1, 5, 6, sections A4, A5, Lyvre), README, `docs/ops/install-libre.md` (T3-6) | F2, F3, F4 | 1 j |

Total : environ 8,5 jours. F1 → (F2 ∥ F3) → (F4 ∥ F5) → F6. Une PR par lot. Le cœur reste vert entre deux lots : Ekylibre n'est retiré qu'en F6.

## 12. Risques et points à porter aux autres équipes

| # | Risque ou point | Porteur | Parade |
|---|---|---|---|
| R1 | H1 non vérifiée (qui peut créer une clé avec proposition) | Fourmy | Rôle `worker` par défaut si H1 est fausse (ADR-13) |
| R2 | Les instructions du MCP Fourmy disent « lecture seule » alors que `proposer_intervention` existe : le modèle peut hésiter | Fourmy | Corriger `apps/api/src/mcp/server.ts:87` ; Aiffel ne transmet pas ces instructions au modèle (schémas figés) |
| R3 | Pas d'idempotence ni d'annulation de proposition dans Fourmy : un nouvel essai réseau peut créer un doublon | Fourmy | Demander `idempotency_key` ou `external_ref` sur `proposer_intervention` ; d'ici là, pas de nouvel essai automatique sur un dépôt |
| R4 | État des brouillons Lyvre non exposé à l'agent | Lyvre | Suivi `unknown` sans notification ; demander un outil `get_draft_status` |
| R5 | Un exploitant doit accepter dans Fourmy ses propres propositions | Produit | Accepté (Q17 b) ; option d'une API d'acceptation à rouvrir plus tard |
| R6 | 120 appels par minute par clé, partagés par toutes les personnes d'une ferme | — | Largement suffisant (un tour fait 1 à 5 appels) ; le suivi fait 1 appel par ferme toutes les 15 min |
| R7 | Le message de l'exploitant (champ `message`) pourrait porter une injection vers un agent côté Fourmy | — | L'auteur est fixé par le code ; le texte du modèle est tronqué et préfixé |
