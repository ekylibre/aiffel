# Aiffel — Spécification des exigences (brainstorm v0.2)

> Statut : brouillon issu de la session `/sc:brainstorm` du 2026-10-24, mis à jour le 2026-12-08.
> La **§10** ajoute les exigences venues de la plateforme Ekylibre (identité, provisioning,
> domaines, staging), des API de Fourmy et de Lyvre telles qu'elles sont livrées, et de la démo.
> Elle prévaut sur les sections 1 à 9 quand elles divergent. Point d'avancement :
> [`../claudedocs/point_avancement_2026-12-08.md`](../claudedocs/point_avancement_2026-12-08.md).
> Conception de T2 (Fourmy, ADR-12/13, Duke, brouillons Lyvre) : [`architecture/t2_fourmy_duke.md`](architecture/t2_fourmy_duke.md).
> Étape suivante : `/sc:workflow` (plan d'implémentation).
>
> **Pivot ADR-10 (fusionné le 2026-11-20).** Ce document garde son cadrage initial pour mémoire,
> mais plusieurs exigences ont évolué depuis : Ekylibre n'est plus le système de référence
> (F-CON-8, F-CON-9), il est remplacé par **Fourmy** ; les exigences d'offre et de facturation
> (F-OFF-\*, F-PAY-\*, F-OSF-\*) sont reprises par le dépôt privé `ekylibre-billing`, qui gère
> désormais les abonnements d'Aiffel, Fourmy et Lyvre. Aiffel s'installe aussi en auto-hébergement
> libre (BYO strict, sans service de facturation). Voir
 [`architecture/pivot_fourmy_billing.md`](architecture/pivot_fourmy_billing.md) et
> [`../claudedocs/workflow_pivot_fourmy_billing.md`](../claudedocs/workflow_pivot_fourmy_billing.md).

## 1. Vision

Aiffel est un **orchestrateur conversationnel pour l'exploitation agricole**. Il fédère les logiciels
que l'agriculteur utilise déjà (open source ou propriétaires) derrière une interface unique et simple
(Telegram, web, puis mobile natif). L'agriculteur active des **agents métier** issus d'un catalogue,
les personnalise, et leur parle en langage naturel. Aiffel sait **où lire** et **où écrire** chaque
donnée, et détient de façon sécurisée les **identifiants** des applications de la ferme.

Aiffel ne remplace pas les logiciels métier : il ne devient pas une nouvelle source de vérité, il
route, croise, contrôle et trace.

## 2. Utilisateurs et rôles

| Rôle | Besoin principal |
|---|---|
| **Exploitant** (propriétaire du compte ferme) | Parler à ses agents, connecter ses logiciels, valider les écritures |
| **Salarié agricole** | Saisir des interventions au champ avec des droits restreints |
| **Conseiller / technicien** (coop, chambre, CER) | Suivre plusieurs fermes, avec un accès délégué et révocable |
| **Intégrateur / éditeur** | Publier des connecteurs et des agents dans le catalogue |
| **Opérateur d'instance** (SaaS ou auto-hébergé) | Administrer une instance Aiffel |

## 3. Exigences fonctionnelles

### 3.1 Canaux
- **F-CAN-1** : conversation via **Telegram** (texte, vocal, photo, localisation).
- **F-CAN-2** : **interface web** pour converser et administrer (connecteurs, agents, droits, historique).
- **F-CAN-3** (après la V1) : application **mobile native** (usage au champ, hors-ligne, GPS).
- **F-CAN-4** : la conversation et le contexte sont continus d'un canal à l'autre pour un même utilisateur.

### 3.2 Connecteurs
- **F-CON-1** : connecteurs vers les logiciels open source (Ekylibre, Lexicon, Lyvre) et propriétaires
  (Mes Parcelles, Geofolia, Smag Farmer).
- **F-CON-2** : stratégie d'accès **mixte** par connecteur : API officielle ou partenariat en priorité,
  automatisation navigateur sinon, import/export de fichiers en dernier recours.
- **F-CON-3** : chaque connecteur déclare ses **capacités** (entités lisibles et écrivables, fraîcheur,
  limites), ce qui permet à Aiffel de router les requêtes.
- **F-CON-4** : une **cartographie des sources** par ferme indique, pour chaque type de donnée
  (parcellaire, interventions, stocks, compta…), quelle application fait foi en lecture et en écriture.
- **F-CON-5** : **Lexicon** (https://lexicon.osfarm.org/, association OSFarm, code MIT) est une base de
  référence complète, **strictement en lecture seule** : Aiffel n'y écrit jamais. Il couvre 54 jeux de données :
  lieux (communes, cadastre, parcelles PAC, météo), exploitations (entreprises, aides PAC, HVE),
  qualité et bio, productions, phytosanitaire ANSES, documents R&D ACTA, etc.
  - Accès : **serveur MCP** (`https://lexicon.osfarm.org/mcp`), API JSON/CSV, ou paquets versionnés à
    charger dans PostgreSQL (option pour les instances auto-hébergées ou hors-ligne).
  - Usages : compléter et contrôler les saisies (produit, dose homologuée, DAR, ZNT), enrichir les réponses
    (parcelle PAC, météo), alimenter les contrôles réglementaires (UC-3).
  - Les données gardent la licence de leur source : Aiffel doit respecter et afficher ces licences, et
    certains jeux sont réservés aux adhérents.
- **F-CON-8** : **Ekylibre** (ERP agricole AGPL-3.0, Rails 5.2, PostgreSQL/PostGIS) est le **système de
  référence opérationnel** de la phase 1 (parcellaire, interventions, stocks, produits). L'équipe
  **peut le faire évoluer** pour les besoins d'Aiffel (branche `5.0-beta`, code local
  `/home/djoulin/projects/ekylibre`, instance de test `*.ekylibre-dev.com`).
  - Multi-tenant par schéma PostgreSQL (gem `apartment`) ; le tenant est résolu par le **sous-domaine**
    (`demo.ekylibre-dev.com` = ferme `demo`) ou par l'en-tête `X-Tenant`. Une ferme Aiffel doit donc
    connaître **l'URL de son instance et son tenant**, et Aiffel doit gérer plusieurs instances
    (SaaS Ekylibre et auto-hébergées).
  - API v2 existante : `cultivable_zones` (index/create/update), `interventions` (index/create/update),
    `products`, `variants`, `procedures`, `farm_profiles/:year`, `farm_accountancy/:year`, `lexicon/*`.
  - Authentification actuelle : `POST /api/v2/tokens` (email + mot de passe), puis l'en-tête
    `Authorization: simple-token <email> <token>`. Ce jeton **n'est pas limité en portée** : il donne
    tous les droits de l'utilisateur et ne connaît pas l'expiration.
  - Ekylibre embarque déjà Lexicon (schéma persistant `lexicon`).
- **F-CON-9** : évolutions Ekylibre requises (à confirmer en design) : **jetons délégués à portée
  limitée** (lecture/écriture par ressource, expiration, révocation, par exemple via OAuth2), un
  **serveur MCP Ekylibre** (ou une interface équivalente), et une extension de l'API aux ressources
  nécessaires à UC-2/UC-3 (stocks, achats, registre phyto, IFT).
- **F-CON-6** : **Lyvre** (comptabilité open source, multi-tenant, en cours de finalisation) est la source
  de vérité comptable pour l'UC-4. Il exposera une API et un **serveur MCP** ; Aiffel doit savoir consommer
  un connecteur de type MCP, en plus des connecteurs API, navigateur et fichiers.
- **F-CON-7** : le multi-tenant de Lyvre doit correspondre au multi-tenant d'Aiffel (une ferme Aiffel est
  rattachée à un tenant Lyvre).

### 3.3 Agents (catalogue et personnalisation)
- **F-AGT-1** : un catalogue d'agents fournis par Aiffel ou par des intégrateurs validés.
- **F-AGT-2** : l'exploitant active, désactive et paramètre un agent (cultures, labels, préférences,
  niveau d'autonomie) sans écrire de code.
- **F-AGT-3** : un agent se compose de briques inspirées d'ECC (voir §6) : skills, règles, hooks
  et mémoire.
- **F-AGT-4** : un routeur choisit l'agent compétent ou en coordonne plusieurs pour une demande.

### 3.3bis Annuaire des communs OSFarm
Source : https://www.osfarm.org/fr/communs/, flux JSON https://www.osfarm.org/data/communs.json
(265 fiches au 2026-10-24, dont 104 logiciels, 93 jeux de données, 40 matériels et 28 modèles ;
champs `id`, `titre`, `url`, `famille`, `categorie`, `licence`, `resume`, `interet`, `mots_cles`,
`techno`, `derniere_activite`, `type`, `partie_de`, `composants`).

- **F-CAT-1** : Aiffel **synchronise périodiquement** l'annuaire, en lecture seule, et l'utilise comme
  **catalogue de solutions** : chaque connecteur ou agent du catalogue Aiffel est relié à la fiche OSFarm
  correspondante (identifiant `id`).
- **F-CAT-2** : un agent « **Conseiller solutions** » répond aux questions du type « quel outil libre
  pour planifier mon maraîchage ? » ou « une API météo gratuite ? » à partir de l'annuaire. Il cite la fiche,
  la licence et la date de dernière activité, et signale si Aiffel sait déjà s'y connecter.
- **F-CAT-3** : l'annuaire sert à **prioriser la feuille de route des connecteurs** (logiciels libres
  ayant une API, catégories « Gestion d'exploitation » et « Données ouvertes et interopérabilité »).
- **F-CAT-4** : Aiffel respecte et affiche la licence de chaque fiche ; aucune donnée de ferme n'est envoyée à OSFarm.
- **F-CAT-5** (contribution) : Aiffel, Lyvre et les connecteurs publiés peuvent être **proposés à
  l'annuaire**. Au 2026-10-24, Ekylibre y figure, mais ni Lyvre ni Aiffel ; et l'entrée « Lex Icon » est un
  projet d'icônes, pas le Lexicon d'OSFarm.

### 3.4 Cas d'usage V1
- **UC-1 Enregistrer une intervention** : « J'ai traité la parcelle des Grands Champs avec X à 1,5 L/ha ».
  Aiffel extrait, complète (date, parcelle, produit via Lexicon), contrôle (dose, DAR, ZNT), présente
  un récapitulatif, et **écrit après confirmation** dans l'application de traçabilité qui fait foi.
- **UC-2 Interroger ses données** : « Combien d'azote sur mes blés ? ». La réponse croise plusieurs
  sources et **cite ses sources**.
- **UC-3 Réglementaire / PAC** : préparation des éléments de déclaration, contrôles de conformité
  (IFT, ZNT, DAR, registre phyto).
- **UC-4 Gestion / compta** : stocks, factures, coûts par parcelle ou par culture.

### 3.5 Écriture et validation
- **F-ECR-1** : toute écriture vers un logiciel tiers passe par une **proposition, une confirmation
  explicite de l'utilisateur, puis l'exécution**.
- **F-ECR-2** : la confirmation est faisable en un geste sur Telegram (boutons inline).
- **F-ECR-3** : chaque écriture est journalisée (qui, quoi, où, quand, sur quelle validation) et
  annulable quand le logiciel cible le permet.
- **F-ECR-4** : les droits d'écriture dépendent du rôle (un salarié peut proposer, l'exploitant valide…).

### 3.6 Coffre d'identifiants
- **F-VLT-1** : stockage des identifiants, jetons OAuth et clés API de chaque application de la ferme.
- **F-VLT-2** : les secrets ne sont **jamais exposés au modèle de langage** ; seuls les connecteurs y
  accèdent, au moment de l'exécution.
- **F-VLT-3** : l'exploitant peut consulter, renouveler et révoquer chaque accès, et révoquer les
  délégations (conseiller).

### 3.7 Mémoire
- **F-MEM-1** : une mémoire par ferme (parcellaire usuel, alias de parcelles, habitudes, préférences).
- **F-MEM-2** : la mémoire est consultable et modifiable par l'exploitant (transparence, RGPD).

## 4. Exigences non fonctionnelles

| ID | Exigence |
|---|---|
| **NF-SEC-1** | Secrets chiffrés au repos, avec clé par tenant ; rotation ; audit des accès |
| **NF-SEC-2** | Protection contre l'injection de prompt (messages, documents et pages web lus par les connecteurs) |
| **NF-SEC-3** | Isolation stricte entre fermes (multi-tenant), y compris pour les conseillers multi-fermes |
| **NF-RGPD** | Hébergement en UE, registre des traitements, export et suppression des données de la ferme |
| **NF-DEP** | Déploiement en SaaS **et** en auto-hébergement (coopératives, chambres) à partir d'un même code |
| **NF-OSS** | Cœur open source (licence à définir) ; connecteurs propriétaires éventuellement séparés |
| **NF-FIA** | Un connecteur en panne ne bloque pas les autres ; dégradation explicite (« Geofolia indisponible ») |
| **NF-TRA** | Traçabilité réglementaire : journal des écritures non modifiable |
| **NF-UX** | Utilisable sans formation ; réponses courtes ; le vocal marche dans un environnement bruyant |
| **NF-PERF** | Réponse conversationnelle < 5 s hors appels aux logiciels tiers lents (à préciser) |
| **NF-IAC-1** (IA de confiance, explicabilité) | Toute réponse factuelle cite ses sources (logiciel, fiche Lexicon, document) ; toute proposition d'écriture montre d'où vient chaque valeur |
| **NF-IAC-2** (hybridation homme-machine) | L'humain décide : validation avant écriture, autonomie réglable par agent (voir Q7) |
| **NF-IAC-3** (droit à l'erreur) | Correction et annulation simples après coup ; Aiffel dit quand il ne sait pas plutôt que d'inventer (hallucination) |
| **NF-SOB** (sobriété numérique) | Utiliser le plus petit modèle suffisant, un modèle local quand c'est possible, et mesurer la consommation par ferme (tokens, énergie) ; surveiller l'effet rebond |
| **NF-SOUV** (souveraineté) | Pouvoir fonctionner avec un fournisseur LLM européen ou un modèle local ; données de ferme hébergées en UE et réversibles |
| **NF-EXT** | Ajouter un connecteur ou un agent ne modifie pas le cœur |

## 5. User stories et critères d'acceptation (échantillon)

**US-1** — En tant qu'exploitant, je dicte une intervention sur Telegram pour ne pas la ressaisir le soir.
- Étant donné une ferme reliée à Ekylibre, quand j'envoie un vocal décrivant un traitement, Aiffel
  m'affiche un récapitulatif structuré avec les boutons *Valider* / *Corriger*.
- Si la dose dépasse l'homologation, ou si la parcelle est en ZNT, Aiffel bloque ou avertit **avant**
  de proposer la validation.
- Après *Valider*, l'intervention apparaît dans Ekylibre et Aiffel me renvoie la référence créée.

**US-2** — En tant que conseiller, je consulte les IFT de mes 30 fermes sans avoir leurs mots de passe.
- Je ne vois que les fermes qui m'ont délégué l'accès ; je n'accède jamais aux identifiants.
- La révocation par l'exploitant prend effet immédiatement.

**US-3** — En tant qu'exploitant, je connecte Geofolia depuis le web.
- Aiffel propose le meilleur mode d'accès disponible (API, sinon identifiants) et explique les risques.
- Un test de connexion confirme l'accès et liste les données disponibles.

**US-4** — En tant qu'intégrateur, je publie un connecteur.
- Le connecteur déclare ses capacités, passe une suite de tests de conformité et une revue de sécurité.

## 6. Intégration du concept ECC

ECC (MIT, https://github.com/affaan-m/ecc) est retenu **sur deux plans** :

**a) Outil de développement d'Aiffel** : plugin ECC dans Claude Code pour l'équipe (plan → TDD →
revue → vérification → mémoire).

**b) Modèle d'exécution des agents agricoles** : on reprend la décomposition d'ECC :

| ECC | Aiffel |
|---|---|
| Agents | Agents métier (traçabilité, agronomie, PAC, gestion) avec un contexte propre |
| Skills | Workflows métier chargés à la demande (« enregistrer un traitement »…) |
| Hooks | Garde-fous **déterministes, hors du LLM** : validation avant écriture, contrôles réglementaires, audit |
| Rules | Réglementation et contraintes de la ferme (bio, HVE, cahiers des charges) |
| Memory / instincts | Mémoire par ferme |
| AgentShield | Revue de sécurité des agents et connecteurs du catalogue |

Le Claude Agent SDK lit nativement ce format (skills, subagents, hooks) : c'est une piste à évaluer
pendant `/sc:design`, sans engagement pour l'instant.

## 6bis. Existant et retour d'expérience

Aiffel **repart de zéro** : c'est un nouveau projet indépendant. Le projet R&D *Assistant personnel de
l'agriculteur multi-canal* (juin 2026, `ekylibre/claudedocs/`) sert de **retour d'expérience**, pas de
base de code imposée.

| Composant existant | Statut pour Aiffel |
|---|---|
| **Duke** (chatbot agricole Python : reconnaissance des entités F1 0,94, STT Whisper, routeur LLM Claude/Mistral/Ollama) | **À évaluer en design** : agent du catalogue, brique réutilisée, ou remplacé |
| **zero-mobile** (React Native Expo, hors-ligne WatermelonDB, pilote Android) | **Non décidé** : support du mobile Aiffel ou nouvelle application (phase 5) |
| **NanoClaw** (Agent SDK, un conteneur par ferme, Telegram) | Non repris ; enseignements ci-dessous |
| **OneCLI** (passerelle qui injecte les identifiants) | **À évaluer en design**, face à un coffre auto-hébergé (exigence NF-DEP) |

**Enseignements à intégrer :**
- **Isolation** : le pilote a dû choisir entre un conteneur par ferme (isolation forte, coût × N) et
  un routage central (isolation logique). Le même arbitrage s'applique à Aiffel (et à Hermes) ; il est à
  trancher en design.
- **Socket Docker** : monté pour lancer les conteneurs d'agents, il donne l'équivalent de root sur l'hôte.
  Aiffel ne doit pas dépendre d'un socket Docker partagé.
- **Jetons Ekylibre complets** : le pilote les a acceptés comme risque résiduel en V1. Aiffel en fait un
  **prérequis** (F-CON-9).
- **Liste blanche des `chat_id`, confirmation avant toute écriture, logs sans contenu ni jeton,
  `chat_id` haché** : à reprendre tels quels.
- **Enrôlement manuel** (fichier YAML édité par un opérateur) : ne passe pas à l'échelle. Aiffel exige un
  **enrôlement en libre-service** (appairage du canal par code depuis le web).
- **WhatsApp** : canal professionnel dominant chez les agriculteurs, à ajouter à la feuille de route après Telegram.
- **Tâches planifiées vers la messagerie** (DAR, stock bas, météo, récap du soir) : besoin confirmé.

## 6ter. Inspirations tirées de l'annuaire OSFarm

Sélection initiale, à revoir en design :

| Fiche | Intérêt pour Aiffel |
|---|---|
| **farmOS** (GPL-2.0), **LiteFarm** (GPL-3.0), **Tania**, **Brinjel** (AGPL-3.0, maraîchage) | Candidats connecteurs « gestion d'exploitation » après Ekylibre, et éléments de comparaison fonctionnelle |
| **Data Food Consortium** (standard OWL/RDF) | Format pivot possible pour les échanges entre connecteurs (produits, catalogues, commandes) |
| **Calculatrice IFT** (ministère) | Référence de calcul pour UC-3, à confronter à Lexicon |
| **Météo-France**, **Open-Meteo**, **IGN** | Sources météo et géographiques (déjà en partie dans Lexicon) pour les alertes et les contrôles de traitement |
| **Triple Performance** (wiki Neayi, CC-BY-SA) | Base de connaissances agronomiques pour les réponses de l'agent agronome (avec citation) |
| **Pl@ntNet** | Identification d'adventices ou de maladies à partir d'une photo envoyée sur Telegram |
| **Traccar**, **Home Assistant**, **OpenRemote** | Données de capteurs et de GPS (Ekylibre a déjà un plugin Traccar) |
| **Gaia** (La Ferme Digitale + OSFarm, IA générative agricole) | Projet frère : convergence à étudier |
| **Mistral AI** | Fournisseur LLM souverain (lié à Q6) |
| **brapi-mcp-server**, **epicpast/nsip** (serveurs MCP agricoles), **ZD-claude-plugin** (agents/skills Claude Code géospatiaux) | Exemples du motif « connecteur MCP » et « skills métier » retenu pour Aiffel |
| **FFT_nano** (agent agricole par SMS), **Agronaut** (agent agronomique local) | Projets comparables : positionnement et bonnes idées |

## 6quater. GAIA et *L'IA des Champs*

**GAIA** (https://www.gaia-ia.org/, La Ferme Digitale + OSFarm, avec Mistral AI) est un **projet distinct**.
Il organise des hackathons d'IA générative agricole pour produire des **prototypes**, sans viser la gestion
complète d'une ferme. Il compte 8 hackathons depuis le SIA 2024 (SIVAL, SPACE, Tech'Elevage, SARA Abidjan),
avec des démonstrateurs Hugging Face (`gaia-mistral` : chatbot, RAG PDF, nuisibles/élevage).

Apports pour Aiffel :
- **Vivier d'agents** : un prototype de hackathon qui a fait ses preuves peut devenir un **agent du catalogue
  Aiffel** (rôle intégrateur, F-AGT-1). Exemples de thèmes : stress thermique, pâturage, rendement en serre,
  analyse de sols, diagnostic de maladies.
- **Banc d'essai** : Aiffel peut proposer aux hackathons un kit (API/MCP de test, ferme `demo`, données
  anonymisées) pour que les prototypes se branchent directement dessus.
- **Sources de données** (mallette GAIA, 27 sources), en complément de Lexicon : E-Phy (ANSES), Agritox,
  EU Pesticides Database, médicaments vétérinaires, Légifrance (Code rural), Agreste, API Triple Performance,
  Open-Meteo/Météo-France, IGN, Pl@ntNet, GBIF, SIRENE. Pour chacune : vérifier si Lexicon la couvre déjà
  avant d'écrire un connecteur.

**_L'IA des Champs — Une autre culture de l'IA_** (Hervé Pillaud, Karine Cailleaux-Breton, David Joulin,
Éditions France Agricole ; glossaire https://ia-des-champs.lovable.app/glossaire, environ 250 termes) :
- Ses principes (IA de confiance, explicabilité, hybridation homme-machine, droit à l'erreur, sobriété,
  souveraineté numérique et alimentaire, gouvernance des données) deviennent les exigences **NF-IAC**,
  **NF-SOB** et **NF-SOUV** (§4).
- Le glossaire sert de **référentiel de vocabulaire** : Aiffel explique ses termes techniques à
  l'agriculteur avec les définitions du livre (onboarding, aide contextuelle), sous réserve de l'accord
  de l'éditeur (Q16).

## 7. Risques identifiés

1. **CGU des éditeurs propriétaires** : l'automatisation avec les identifiants de l'agriculteur peut
   être interdite ou bloquée. Aucune relation n'existe aujourd'hui avec Isagri, Smag ou les Chambres :
   les connecteurs propriétaires sont repoussés en phase 4, et une démarche de partenariat est à lancer
   d'ici là.
2. **Responsabilité du coffre d'identifiants** : cible de grande valeur ; responsabilité juridique en cas de fuite.
3. **Erreur réglementaire** : une intervention mal enregistrée a des conséquences en cas de contrôle.
   D'où la validation humaine et les hooks déterministes.
4. **Périmètre V1** : traité par le découpage en phases (§9).
6. **Dépendance à Lyvre** : il est encore en cours de finalisation, donc son API et son MCP peuvent évoluer
   avant la phase 3.
5. **Sources contradictoires** : la même donnée diffère entre deux logiciels.

## 8. Questions ouvertes

- ~~Q1~~ : tranchée, voir §9.
- ~~Q2~~ : Lyvre est la comptabilité open source multi-tenant, avec une API et un MCP (voir F-CON-6).
- ~~Q3~~ : aucune relation éditeur pour l'instant (voir risque 1).
- **Q10** : rôle de Duke dans Aiffel ?
- **Q11** : l'application mobile d'Aiffel est-elle zero-mobile ou une nouvelle application ?
- **Q12** : coffre d'identifiants : OneCLI, Vault/OpenBao, Infisical ou solution maison ?
- **Q13** : isolation des agents : un conteneur par ferme ou un routage central avec isolation logique ?
- **Q14** : quelle est la licence du flux `communs.json`, et peut-on proposer des fiches (Lyvre, Aiffel) ?
- ~~Q15~~ : GAIA est un projet distinct (hackathons de prototypes) ; voir §6quater.
- **Q16** : peut-on réutiliser le glossaire de *L'IA des Champs* dans Aiffel (droits de l'éditeur) ?
- **Q9** : quand l'API et le MCP de Lyvre seront-ils stables ? Qui en maintient le contrat ?
- **Q4** : modèle économique (abonnement ferme, licence structure, catalogue payant) ?
- **Q5** : licence open source du cœur (AGPL, Apache-2.0…) ?
- **Q6** : quel(s) fournisseur(s) de LLM, et les instances auto-hébergées doivent-elles pouvoir utiliser un modèle local ?
- **Q7** : quel niveau d'autonomie autoriser plus tard (écriture sans validation pour les actions à faible risque) ?
- **Q8** : exigences hors-ligne pour le mobile ?

## 9. Découpage en phases (validé)

| Phase | Périmètre | Connecteurs | Canal |
|---|---|---|---|
| **1 — MVP** | UC-1 Enregistrer une intervention, UC-2 Interroger ses données | Ekylibre, Lexicon | Telegram |
| **2** | Administration (connecteurs, agents, droits, délégation conseiller) et conversation | idem | Web |
| **3** | UC-3 Réglementaire / PAC, UC-4 Gestion / compta | + Lyvre (API/MCP) | Telegram + Web |
| **4** | Logiciels propriétaires (mode d'accès mixte) | + Mes Parcelles, Geofolia, Smag Farmer | idem |
| **5** | Application mobile native, marketplace intégrateurs | — | + Mobile |

> Depuis le pivot ADR-10, la **phase 1 cible Fourmy** à la place d'Ekylibre, et Lyvre (lecture)
> est déjà livré (T4), en avance sur la phase 3.

## 10. Mise à jour du 2026-12-08 : plateforme Ekylibre, Fourmy et Lyvre réels

Sources :
- dossier Drive « Ekylibre » : ADR Identité commune, Keycloak (exigences, conception, exploitation), Plan des domaines, Staging, Démo unifiée GAEC JOULIN, Hermes, Messagerie et Zammad, Fourmy face au guide SMAG ;
- dépôts `fourmy` (`docs/acces-externes.md`, `docs/provisioning.md`) et `lyvre` (`doc/api_mcp.md`, `claudedocs/besoins_api_mcp_aiffel.md`).

Les ID suivent les familles existantes ; les nouvelles familles sont F-ID (identité), F-PRV (provisioning), F-ENV (environnements) et F-PLT (plateforme).

### 10.1 Connecteur Fourmy (remplace F-CON-8 et F-CON-9)

- **F-CON-10** : Aiffel consomme le **serveur MCP de Fourmy** (`https://<fourmy>/mcp`, Streamable HTTP).
  Le REST `/api/v1` décrit par `openapi.json` sert de repli. Aucun protocole propre à Aiffel n'est demandé à Fourmy.
- **F-CON-11** : outils couverts.
  - Les **15 lectures** : `fermes`, `parcelles`, `fiche_parcelle`, `interventions_periode`, `detail_intervention`, `interventions_prevues`, `registre_phyto`, `assolement`, `activites`, `stock`, `materiels`, `controles_certification`, `plantations`, `receptions`, `chai`.
  - **`proposer_intervention`** (`access="propose"`) et **`etat_propositions`**.
  - Les schémas sont figés comme pour Lexicon et Lyvre.
  - L'outil est absent si le module Fourmy correspondant n'est pas ouvert à l'accès.
- **F-CON-12** : authentification par **clé `fmy_…` par ferme** (décision Q20).
  - En mode libre, l'exploitant colle la clé sur une page web ouverte par un lien à usage unique, comme pour Lyvre.
  - En mode hébergé, le provisioning la transmet (F-PRV-3).
  - La clé est rangée chiffrée dans le coffre et n'est jamais vue par le modèle (F-VLT-2).
  - Elle doit ouvrir les modules utiles en « Lecture et propositions ».
  - L'OAuth 2.1 de Fourmy (client `aiffel`) est hors périmètre ; ce sera une option possible plus tard.
  - Conséquence : Fourmy voit un seul compte de service par ferme, et le plafond de ses droits ne suit plus le rôle de chaque salarié.
    C'est donc **Aiffel qui filtre par rôle**, comme aujourd'hui, et chaque proposition porte le **nom de l'auteur** Telegram.
- **F-CON-13** : **la validation se fait dans Fourmy seulement** (décision Q17, option b).
  - L'agent dépose directement la proposition avec `proposer_intervention`, sans bouton Valider côté Aiffel.
  - Un `owner` la valide dans l'écran « À valider » de Fourmy (expiration après 90 jours).
  - Aiffel restitue aussitôt la référence de la proposition et les **contrôles** renvoyés par Fourmy (phyto, ZNT, nitrates, HVE, AB, appellation).
  - Il suit ensuite l'état de la proposition (en attente, acceptée, corrigée, refusée, expirée) et en informe l'auteur.
  - Voir F-ECR-5.
- **F-CON-14** : erreurs.
  - 422 (parcelle hors périmètre, produit inconnu) : le modèle la voit et reformule.
  - 429 (120 appels par minute, 10 000 par jour) : nouvel essai différé.
  - 403 (ferme suspendue) : message d'abonnement, pas d'erreur technique.
  - Pagination par curseur (50 éléments).
- **F-CON-15** : le connecteur Ekylibre est supprimé du cœur une fois F-CON-10 à F-CON-14 livrés (décision du pivot).
  Le client MCP de la démo (`extensions/aiffel-demo/.../fourmy.py`) sert de point de départ.

### 10.2 Connecteur Lyvre (précise F-CON-6 et F-CON-7)

- **F-CON-16** : Lyvre est lu par ses **outils d'agent REST** (`/api/v1/agent/tools`), avec une clé `lyv_…` liée à une structure et à un utilisateur.
  - L'instantané des outils est régénéré à chaque version de Lyvre.
  - Un test signale tout outil apparu ou disparu.
- **F-CON-17** : Aiffel **écrit des brouillons dans Lyvre** (décision Q18). Les outils concernés sont `create_purchase_draft`, `attach_document`, `create_supplier` et `create_entry_draft`, plus le dépôt de pièces `POST /agent/files`.
  - Usage prioritaire (A5 de Lyvre) : saisie d'achats et de dépenses, notamment par une **photo de facture** envoyée sur Telegram et transmise en mémoire, sans écriture sur disque.
  - Les brouillons se valident dans Lyvre (file « à vérifier », badge « Aiffel »).
  - `access="propose"` ; idempotence par `idempotency_key` et `external_ref`.
  - Les brouillons sont réservés aux exploitants, comme la lecture.
  - La clé Lyvre doit être celle d'un utilisateur qui a le droit d'écrire (pas un expert-comptable) et ouvrir les domaines `accounting`, `purchases` et `parties`.
  - Aucun outil Lyvre n'écrit en définitif : le test bloquant `test_no_lyvre_write_tool` devient « **aucun outil Lyvre hors lecture et brouillons** », avec une liste fermée.
- **F-CON-18** : lien Fourmy → Lyvre. Une intervention acceptée dans Fourmy peut produire un brouillon Lyvre portant `external_ref = fourmy:<type>/<id>`, à valider avec les deux équipes.

### 10.3 Identité commune (Keycloak `id.ekylibre.farm`)

- **F-ID-1** : en mode hébergé, Aiffel est un **client OIDC générique**.
  - Configuration par `ISSUER`, `CLIENT_ID` et `CLIENT_SECRET`, découverte par `.well-known`, aucun SDK propre à Keycloak.
  - Le client `aiffel` est déjà déclaré dans les realms `ekylibre-farm` et `ekylibre-dev`.
- **F-ID-2** : un compte se lie par la paire **`(issuer, sub)`**, jamais par l'e-mail seul. Un jeton d'un autre realm que celui de l'environnement est refusé.
- **F-ID-3** : l'accès exige le groupe **`app:aiffel`**. La ferme est désignée par `farm:<farm_id>` dans `groups`. Le retrait du groupe (suspension) coupe l'accès sans supprimer l'identité.
- **F-ID-4** : appairage Telegram en mode hébergé.
  - Le lien d'appairage ouvre la connexion OIDC et lie le chat au `sub`. Seule cette première liaison passe par le web.
  - La même connexion servira l'interface web (F-CAN-2).
- **F-ID-5** : en **mode libre**, l'authentification locale reste le défaut. Aucune fonction n'est réservée à OIDC.
- **F-ID-6** : aucune identité existante n'est importée (les comptes d'`app.aiffel.org` étaient des tests).

### 10.4 Provisioning par billing (remplace ADR-10 §4.6)

- **F-PRV-1** : Aiffel implémente le **contrat commun de provisioning v1**, déjà implémenté par Fourmy et Lyvre.
  - Route : `POST /api/v1/provisioning/accounts`, idempotente sur `sub`, avec lecture, modification, usage, jeu d'exemple, export et suppression.
  - Le jeton est un jeton client credentials Keycloak : `azp=billing-provisioning`, `aud=aiffel`, scope `provisioning:aiffel`.
- **F-PRV-2** : chaque ferme a un état **`active` ou `suspended`** (suspendue : accès refusé, message d'abonnement), un `data_mode` (`empty`, `sample` ou `real`), des `options` et des `quotas`.
- **F-PRV-3** : le provisioning transmet à Aiffel les **clés machine de la ferme** vers Fourmy (`fmy_…`, lecture et propositions) et Lyvre (`lyv_…`, lecture et brouillons). C'est le seul mode d'accès retenu (Q20). Aiffel les range chiffrées ; billing ne les garde pas.
  - Le code d'appairage Telegram part dans l'e-mail de bienvenue de billing.
  - Rotation et révocation à la résiliation : **Q21**.
- **F-PRV-4** : `GET /health` renvoie `contract: 1` ; les compteurs d'usage sont agrégés, sans contenu.

### 10.5 Environnements, domaines, exploitation

- **F-ENV-1** : domaines.
  - **`aiffel.ekylibre.farm`** (production payante) et **`aiffel.ekylibre-dev.com`** (staging).
  - `demo.aiffel.org` (démo, hors billing et Keycloak) et `dev.aiffel.org` (testeurs).
  - `aiffel.org` pour la vitrine du logiciel libre.
  - **`app.aiffel.org` est retiré sans redirection**, après la migration du VPS Hostinger vers Eyona.
- **F-ENV-2** : staging sur le modèle de Fourmy et Lyvre.
  - Un seul `docker/compose.stack.yml`, `APP_ENVIRONMENT=staging|production` vérifié au démarrage, bandeau « Recette ».
  - Promotion par `ek-promote` sans reconstruire l'image.
  - En recette : essai de 30 jours sans paiement.
- **F-ENV-3** : Docker Swarm piloté par Dokploy, avec ces contraintes :
  - images tirées de `registry.ekylibre.farm` ;
  - secrets Infisical par environnement ;
  - accès à Fourmy, Lyvre et Keycloak par leurs noms publics en alias de `lan-relay` ;
  - courrier par `smtp-out05` (SPF et DKIM d'`aiffel.org` à compléter) ;
  - sauvegarde `ek-backup` (étiquette `ekylibre.backup=false` pour les bases jetables).
- **F-ENV-4** : supervision. `GET /health` est sondé par blackbox (Prometheus, Alertmanager vers le bot d'alertes).
- **F-ENV-5** : chaque environnement a ses propres clés S3, limitées à son préfixe. La démo ne doit plus partager les clés `S3_STGS_*`.

### 10.6 Plateforme et support

- **F-PLT-1** : règle de la plateforme, « toute app expose une API et un serveur MCP ».
  - Pour Aiffel, au minimum un **MCP de diagnostic en lecture** : ferme provisionnée, connexions et leur état, derniers échecs d'outils, sans contenu de conversation.
  - Il sert à Hermes (agent de support) et au support Zammad. Périmètre exact : **Q22**.
- **F-PLT-2** : les événements de Fourmy (outbox CloudEvents) seront consommés quand ils seront exposés.
  Ils serviront aux notifications proactives (proposition acceptée ou refusée, DAR, stock bas), besoin déjà noté au §6bis.

### 10.7 Agent, démo et discours

- **F-AGT-5** : **Duke** (icône de hibou) est **le nom de l'agent d'Aiffel** (décision Q19), dans le cœur comme dans la démo et l'offre hébergée.
  - La persona passe de l'extension `aiffel-demo` à `runtime/agents/` dans le cœur.
  - La démo ne garde que ce qui lui est propre (ferme fictive, budget, conversations publiques).
  - Le nom du bot Telegram reste propre à chaque instance.
- **F-AGT-6** : Duke **ne promet pas** ce que les logiciels ne font pas encore :
  - déclaration PAC ;
  - saisie hors ligne ;
  - plan de fumure hors Nouvelle-Aquitaine ;
  - élevage ;
  - ETA ;
  - marges côté Fourmy (elles existent dans Lyvre).
  Il signale les données incohérentes plutôt que de les lisser (ex. stock négatif).
- **F-AGT-7** : priorité réglementaire. Le **registre phyto électronique** devient obligatoire au 01/01/2027.
  UC-1 (proposer l'intervention), puis la lecture `registre_phyto`, et UC-3 passent avant les autres cas d'usage.
- **US-1 (révisée)** :
  - Étant donné une ferme reliée à **Fourmy**, quand j'envoie un vocal décrivant un traitement, Aiffel affiche le récapitulatif et les contrôles de Fourmy.
  - Duke dépose aussitôt la proposition dans Fourmy (sans bouton Valider) et me renvoie sa référence et ses alertes.
    Si un contrôle est au rouge (dose, ZNT, DAR), il me le dit en premier.
  - Quand l'exploitant l'accepte, la corrige ou la refuse dans Fourmy, Duke me le dit.

### 10.7bis Écriture et validation (remplace F-ECR-1, F-ECR-2 et F-ECR-4)

- **F-ECR-5** : **Aiffel n'écrit jamais en définitif dans un logiciel tiers.**
  - Il ne dépose que des **propositions** (Fourmy) ou des **brouillons** (Lyvre), qu'un humain valide **dans le logiciel cible**.
  - Il n'y a plus de bouton Valider ni de `PendingAction` dans Aiffel.
  - `/droits` et `memberships.can_validate` disparaissent : seul le logiciel cible décide qui valide.
- **F-ECR-6** : un outil d'écriture n'appelle qu'une **liste fermée** de points d'entrée « proposition ou brouillon ».
  Un test bloquant remplace `test_no_code_path_from_the_agent_to_an_ekylibre_write` : aucun chemin de code ne mène à un autre point d'écriture.
- **F-ECR-7** : chaque dépôt est journalisé dans `audit_log` : auteur, ferme, logiciel, référence de la proposition ou du brouillon, et état ultérieur.
  F-ECR-3 (traçabilité) est maintenu.
- **F-ECR-8** : un connecteur vers un logiciel **sans file de validation** (propriétaires, phase 4) n'a **pas d'outil d'écriture**.
  Rouvrir ce point demandera une nouvelle décision : retour d'une validation dans Aiffel, ou partenariat avec l'éditeur.
- **F-MEM-3** : la mémoire de la ferme (alias de parcelles, bouton « Retenir ») n'est pas une écriture dans un logiciel tiers. Son bouton de confirmation est maintenu.

> **À réviser au moment de l'implémentation (T2)** :
> - règles non négociables 1 et 6 du `CLAUDE.md` ;
> - sections « Agent (A4) » et « Comptabilité » du `CLAUDE.md` ;
> - ADR-04 (`docs/architecture/phase1.md`) : à remplacer par un nouvel ADR ;
> - `aiffel/actions/`, les callbacks `act:*` et `rights:*` de `aiffel/channels/handlers.py`, `aiffel/rights.py` ;
> - `tests/integration/test_validated_writes.py`.

### 10.8 Questions

Tranchées le 2026-12-08 :
- ~~**Q17**~~ (double validation) : **option b**. Duke dépose la proposition directement ; la validation se fait dans Fourmy seulement. Le bouton Valider d'Aiffel est retiré (F-CON-13, F-ECR-5).
- ~~**Q18**~~ (écriture dans Lyvre) : **oui, en brouillons** validés dans Lyvre (F-CON-17).
- ~~**Q19**~~ (nom de l'agent) : **Duke** est le nom de l'agent d'Aiffel (F-AGT-5).
- ~~**Q20**~~ (accès à Fourmy) : **clé par ferme** (`fmy_…`), sans OAuth (F-CON-12, F-PRV-3).

Encore ouvertes :
- **Q21** : rotation et révocation des clés machine par ferme à la résiliation ; qui les régénère ?
- **Q22** : périmètre du MCP de diagnostic d'Aiffel (F-PLT-1), et Hermes y accède-t-il en production ?
- **Q23** : numéro de l'ADR d'identité dans ce dépôt. Le document Drive propose un « ADR-11 » ; l'ADR du Drive est encore un brouillon, et sa topologie (un realm, deux instances) diffère de celle déployée (deux realms, une instance).
- **Q24** : grille tarifaire du pack Aiffel + Fourmy + Lyvre : essai, puis paiement annuel avec frais d'installation, mais aucun prix n'est fixé.

Questions anciennes tranchées depuis le 2026-10-24 :
- **Q5** : AGPL-3.0 (#41, #42).
- **Q6** : catalogue de fournisseurs validés par le banc, clé par ferme possible (`aiffel/providers/catalog.py`).
- **Q9** : les outils d'agent de Lyvre sont stables (lots AK1–AK4, 08/11). Le contrat est tenu par l'équipe Lyvre (`doc/api_mcp.md`).
- **Q4** : partiellement tranchée. Abonnement en pack, porté par `ekylibre-billing` et payé par Stancer ; les prix restent ouverts (Q24).
