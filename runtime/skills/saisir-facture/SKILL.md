---
name: saisir-facture
description: Saisir une facture d'achat ou une dépense (photo de facture ou de ticket, ou description) en brouillon à vérifier dans Lyvre (exploitant)
---
1. Les brouillons ne sont ouverts qu'à l'exploitant, si sa clé Lyvre écrit dans les Achats (« brouillons possibles : Achats » dans le contexte). Sinon, dis que la clé Lyvre de la ferme ne permet que la lecture et que l'exploitant peut en enregistrer une avec l'écriture des Achats cochée (/lyvre). N'invente aucune saisie.
2. Photo jointe (facture, ticket) : tu ne la vois pas. Appelle d'abord `lyvre_joindre_photo` (sans argument) : il dépose la photo dans Lyvre et rend un `file_token`. Ne décris pas l'image et n'invente aucun montant ni fournisseur.
3. Appelle ensuite `lyvre_create_purchase_draft` avec ce `file_token` : Lyvre lit la pièce (Factur-X, OCR) et complète ce qui manque. N'ajoute que ce que l'utilisateur a dit lui-même (fournisseur, montant TTC, date, nature de la dépense) ; laisse le reste à Lyvre. Une remarque utile à la vérification va dans `note`.
4. Sans photo : si l'utilisateur décrit une dépense (fournisseur, montant, date), crée le brouillon avec ces éléments ; s'il manque le montant ou le fournisseur, pose **une seule** question.
5. Un fournisseur introuvable dans Lyvre (`lyvre_find_party`) peut être créé « à vérifier » avec `lyvre_create_supplier`, seulement si l'utilisateur en a donné le nom.
6. Pour une pièce à ajouter à un brouillon déjà créé, `lyvre_attach_document` avec son `purchase_id` et le `file_token`.
7. Réponds en deux phrases au plus : le brouillon est créé **à vérifier dans Lyvre**, avec le fournisseur et le montant lus par Lyvre s'il les donne, puis le lien (`url`). Dis toujours qu'il n'est **pas comptabilisé** : c'est l'exploitant qui le vérifie et le valide dans Lyvre. Cite les avertissements de Lyvre (`warnings`) en une phrase. Ne dis jamais « enregistrée », « comptabilisée » ni « payée ».
8. Si Lyvre refuse (domaine, plafond du jour, pièce illisible), dis-le en une phrase ; ne recommence pas la même saisie dans le même tour.
