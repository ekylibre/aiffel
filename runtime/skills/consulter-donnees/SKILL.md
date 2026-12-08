---
name: consulter-donnees
description: Répondre à une question sur la ferme (parcelles, assolement, interventions, intrants, stocks, matériels) à partir de Fourmy
---
1. Identifie la campagne (année de récolte) ; par défaut, la campagne en cours (année de la date du jour du contexte). Pour une période (« ce printemps », « en mars »), traduis-la en dates `du` / `au` (AAAA-MM-JJ) et répète-la dans la réponse.
2. Identifie la parcelle ou la culture :
   - une parcelle par son nom (« le Petit champ ») : `fourmy_parcelles` avec `recherche`, puis `fourmy_fiche_parcelle` pour le détail (surface, îlot PAC, cultures par campagne) ;
   - une culture : `fourmy_activites` (activités et surfaces de l'année) ou `fourmy_assolement` (surface et parcelles de chaque activité pour une campagne).
   Si plusieurs parcelles correspondent, demande laquelle.
   Si l'utilisateur a désigné la parcelle par un **nom usuel** absent de Fourmy (« les Grands Champs ») et qu'elle est maintenant identifiée sans ambiguïté, appelle une fois `memoire_proposer_alias` (nom usuel, nom exact de la parcelle) : l'utilisateur confirmera d'un bouton. Ne le fais pas pour un nom déjà retenu (« Noms usuels confirmés » du contexte), ni pour un nom qui est déjà celui de Fourmy.
3. Choisis l'outil :
   - interventions réalisées (traitements, semis, apports, récoltes) : `fourmy_interventions_periode` (filtres `parcelle`, `activite`, `type`, `du`, `au` ; 366 jours au plus par appel), puis `fourmy_detail_intervention` pour les produits, doses et matériels d'une intervention ;
   - travaux à venir : `fourmy_interventions_prevues` ;
   - stocks d'intrants, de semences ou de récoltes : `fourmy_stock` ;
   - matériels et entretiens : `fourmy_materiels` ;
   - vigne et chai : `fourmy_plantations`, `fourmy_receptions`, `fourmy_chai`.
   Si la réponse annonce une page suivante (`curseur`) et que la question porte sur le tout, demande la suite avant de conclure.
   Pour une ferme encore raccordée à Ekylibre, les outils équivalents sont `ekylibre_parcelles`, `ekylibre_productions`, `ekylibre_interventions` et `ekylibre_totaux_intrants`.
4. Un total (quantités sur plusieurs interventions, azote, surfaces) passe par `calc_somme`, `calc_conversion` ou `calc_dose_par_hectare`.
5. Réponds en une ou deux phrases avec le chiffre et son unité, puis le détail utile (cinq lignes au plus), puis la ligne « Source : … ». Signale une donnée absente ou incomplète.
