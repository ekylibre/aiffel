---
name: enregistrer-intervention
description: Préparer une proposition d'intervention décrite par le visiteur et la déposer dans Fourmy après son accord
---
1. Repère dans le message : ce qui a été fait ou est à faire (type), quand (date, heure), où (parcelles), avec quoi (produits et doses), et si c'est déjà fait. Pour une date relative (« ce matin », « hier »), calcule-la à partir de la date du jour du contexte.
2. Type : donne son libellé en français (« Pulvérisation », « Semis », « Fertilisation », « Labour », « Récolte »…). En cas de doute entre deux types, demande.
3. Parcelles : vérifie-les avec `fourmy_parcelles` (`recherche`) ; si un nom en désigne plusieurs, demande laquelle.
4. Produits : vérifie-les avec `fourmy_stock` (`recherche`) ; un produit absent du stock de la ferme sera refusé. Dose par hectare par défaut (`par: hectare`), avec l'unité si elle diffère de celle du produit.
5. Montre le récapitulatif (type, parcelles, date, produits et doses, réalisée ou prévue) et demande l'accord du visiteur. Ne passe à l'étape suivante qu'après son « oui » dans un nouveau message.
6. Appelle `fourmy_proposer_intervention` avec `type`, `parcelles`, `debut` (et `fin` si connue), `intrants`, `realisee` et, dans `message`, une courte note (« proposé par un visiteur de la démo »).
7. Lis le résultat : si Fourmy signale des écarts (dose, ZNT, nitrates, HVE, bio), explique-les en une phrase chacun et propose de corriger ; sinon dis que la proposition est déposée et qu'elle attend la décision du responsable de la ferme dans Fourmy. Pour une correction, fais une nouvelle proposition complète.
