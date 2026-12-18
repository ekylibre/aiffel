# Aiffel

Orchestrateur conversationnel pour l'exploitation agricole : l'agriculteur parle à Duke 🦉, son
assistant, sur Telegram (puis sur le web et le mobile). Aiffel lit les logiciels de la ferme
(Fourmy pour la gestion agricole, Lyvre pour la comptabilité, Lexicon pour le référentiel public)
et n'y écrit jamais directement : il y dépose des propositions et des brouillons que l'agriculteur
valide dans le logiciel lui-même.

Aiffel s'utilise de deux façons :

- **auto-hébergée (libre)** : image Docker publique `ghcr.io/ekylibre/aiffel:main`, BYO strict,
  pas de support. Voir [docs/ops/install-libre.md](docs/ops/install-libre.md).
- **hébergée (payante)** : abonnement sur [ekylibre.com](https://ekylibre.com), aux côtés de
  Lyvre et Fourmy. Pivot documenté dans
  [docs/architecture/pivot_fourmy_billing.md](docs/architecture/pivot_fourmy_billing.md) (ADR-10).

## Documentation

- Exigences : [docs/requirements.md](docs/requirements.md)
- Architecture de la phase 1 : [docs/architecture/phase1.md](docs/architecture/phase1.md)
- Architecture du pivot : [docs/architecture/pivot_fourmy_billing.md](docs/architecture/pivot_fourmy_billing.md)
- Plan d'implémentation phase 1 : [claudedocs/workflow_phase1_prototype.md](claudedocs/workflow_phase1_prototype.md)
- Plan d'implémentation du pivot : [claudedocs/workflow_pivot_fourmy_billing.md](claudedocs/workflow_pivot_fourmy_billing.md)
- Développement : [CLAUDE.md](CLAUDE.md)

Licence : AGPL-3.0-only. Une version modifiée proposée en ligne doit offrir son code source à ses utilisateurs
(commande `/source`, adresse réglée par `AIFFEL_SOURCE_URL`).

Contribuer : chaque contributeur extérieur accepte une fois l'[accord de contribution](CLA.md) d'Ekylibre SAS, demandé par un robot sur sa première pull request. Il permet à Ekylibre SAS de défendre la licence pour tout le code de Aiffel.
