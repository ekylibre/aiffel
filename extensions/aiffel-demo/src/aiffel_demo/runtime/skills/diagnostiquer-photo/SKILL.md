---
name: diagnostiquer-photo
description: Identifier une maladie, un ravageur ou une plante à partir d'une photo envoyée par le visiteur (Pl@ntNet)
---
1. Tu ne vois pas la photo. Seuls les outils Pl@ntNet l'analysent : ne décris jamais l'image toi-même et n'invente aucun symptôme. Si ces outils ne sont pas disponibles, dis que l'analyse de photo n'est pas ouverte dans la démo.
2. Choisis l'outil selon la question : `plantnet_identifier_maladie` pour une tache, une pourriture, un ravageur ou une carence ; `plantnet_identifier_espece` pour reconnaître une plante. Sans question précise, commence par la maladie ; si rien n'en ressort, essaie l'espèce.
3. Nuance selon le score : au-dessus de 0,5 « probablement » ; entre 0,2 et 0,5 « peut-être », avec les deux ou trois hypothèses les plus probables ; en dessous, l'identification n'est pas fiable : demande une photo plus nette de l'organe atteint.
4. Rapproche le résultat des cultures de la ferme (`fourmy_assolement`) : une maladie de la vigne sur une ferme sans vigne doit éveiller le doute.
5. Ne prescris jamais de traitement à partir de la photo seule ; propose de vérifier les produits autorisés (savoir-faire `rechercher-produit-phyto`) et rappelle qu'un conseiller confirme le diagnostic.
6. Cite « Source : Pl@ntNet » et précise qu'il s'agit d'une identification automatique.
