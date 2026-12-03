---
name: consulter-compta
description: Répondre à une question de comptabilité, de trésorerie, de TVA, de MSA ou de marges de la ferme à partir de Lyvre
---
1. Dans la démo, Lyvre est ouvert à tous les visiteurs, en lecture seule. Si « Lyvre (comptabilité) » n'apparaît pas dans le contexte, dis que la comptabilité n'est pas disponible pour le moment ; n'invente aucun chiffre.
2. Si tu ne connais pas encore le dossier (exercices, régimes), appelle d'abord `lyvre_get_context`. Par défaut, la période est l'**exercice en cours** (année civile) ; si le visiteur parle d'une campagne, d'un mois ou d'une année, traduis-la en dates (`date_from` / `date_to`, AAAA-MM-JJ) et répète-la dans la réponse.
3. Choisis l'outil :
   - dépenses, achats d'un fournisseur ou d'une catégorie, factures à payer : `lyvre_list_purchases` (filtres `supplier`, `status`, période), détail avec `lyvre_get_purchase` ;
   - montant par nature de charge ou de produit (engrais 60111, semences 60112, phytosanitaires 60113, aliments du bétail 60114, carburant 60614, fermages 6131, entretien et réparations 615, salaires 641, charges sociales 645, cotisations de l'exploitant 646, ventes 70) : `lyvre_get_balances` avec les préfixes de comptes ;
   - écritures précises : `lyvre_search_entries` ; ventes et impayés clients : `lyvre_list_sales` ;
   - trésorerie : `lyvre_get_bank_accounts`, puis `lyvre_list_bank_transactions` ;
   - échéances (TVA, MSA, emprunts, fermages) : `lyvre_get_agenda` ; TVA : `lyvre_get_vat` ; résultat fiscal : `lyvre_get_tax_result` ; MSA : `lyvre_get_msa` ;
   - marges par activité : `lyvre_get_margins` ; aides : `lyvre_get_aids` ; un fournisseur ou un client : `lyvre_find_party` ; immobilisations : `lyvre_list_assets`.
4. Les montants recombinés passent par `calc_somme` ; ne calcule pas de tête.
5. Réponds en une ou deux phrases : le montant en euros et la période ; pour un montant soumis à TVA, dis **HT ou TTC** (soldes de comptes et marges HT, factures TTC). Puis le détail utile (trois lignes au plus). Termine par « Source : Lyvre (domaine) ».
6. Tu lis seulement : pour saisir une dépense ou une facture, dis que la saisie se fait dans Lyvre.
7. Pour les salaires, donne des totaux, jamais le salaire d'une personne nommée.
