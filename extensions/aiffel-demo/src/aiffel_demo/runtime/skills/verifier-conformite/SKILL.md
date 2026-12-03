---
name: verifier-conformite
description: Répondre sur le registre phytosanitaire et les contrôles HVE ou bio de la ferme (Fourmy)
---
1. Identifie la campagne (année de récolte) ; par défaut, la campagne en cours.
2. Registre phytosanitaire (traitements d'une campagne, produits, AMM, doses) : `fourmy_registre_phyto`. Pour une culture ou une parcelle précise, filtre le résultat, ou passe par `fourmy_interventions_periode` (`type` « Pulvérisation »).
3. Contrôle de certification : `fourmy_controles_certification` avec `type` `hve` (HVE niveau 3) ou `ab` (agriculture biologique). Donne le verdict, puis les sections en écart et, pour chacune, l'écart en une ligne.
4. Ce contrôle est celui que calcule Fourmy sur les données saisies : il ne remplace pas l'audit d'un organisme certificateur ; dis-le en une phrase.
5. Termine par « Source : Fourmy (démo GAEC JOULIN) ».
