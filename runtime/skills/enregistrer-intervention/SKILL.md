---
name: enregistrer-intervention
description: Préparer une intervention décrite par l'utilisateur et la proposer dans Fourmy, où le responsable de la ferme la valide
---
1. Repère dans le message : ce qui a été fait ou est à faire (type), quand (date, heure), où (parcelles), avec quoi (produits et doses), et si c'est déjà fait. Pour une date relative (« ce matin », « hier »), calcule-la à partir de la date du jour du contexte.
2. Type : donne son libellé en français (« Pulvérisation », « Semis », « Fertilisation », « Labour », « Récolte »…). En cas de doute entre deux types, demande.
3. Parcelles : vérifie-les avec `fourmy_parcelles` (`recherche`) ; si un nom en désigne plusieurs, demande laquelle.
   Si l'utilisateur a désigné la parcelle par un **nom usuel** absent de Fourmy (« les Grands Champs ») et qu'elle est maintenant identifiée sans ambiguïté, appelle une fois `memoire_proposer_alias` (nom usuel, nom exact de la parcelle) : l'utilisateur confirmera d'un bouton. Ne le fais pas pour un nom déjà retenu (« Noms usuels confirmés » du contexte), ni pour un nom qui est déjà celui de Fourmy.
4. Produits : vérifie-les avec `fourmy_stock` (`recherche`) ; un produit absent du stock de la ferme sera refusé. Dose par hectare par défaut (`par: hectare`), avec l'unité si elle diffère de celle du produit.
5. S'il manque une information indispensable (parcelle, date, produit ou dose d'un traitement), pose **une seule** question courte.
6. Appelle `fourmy_proposer_intervention` avec `type`, `parcelles`, `debut` (et `fin` si connue), `intrants`, `realisee` et, si utile, une courte note dans `message` (l'auteur y est ajouté par Aiffel).
7. Lis le résultat : cite d'abord les contrôles en alerte (dose, ZNT, nitrates, HVE, bio), une phrase chacun, puis dis que la proposition n° … est déposée et attend la décision du responsable dans Fourmy. Pour une correction, fais une nouvelle proposition complète.
