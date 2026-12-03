# aiffel-demo

Démo publique d'Aiffel : Duke, l'assistant du GAEC JOULIN, sur le jeu de démonstration
[ekylibre/demo-data](https://github.com/ekylibre/demo-data) (CC-BY-SA-4.0). Inactive hors d'une
instance de démo.

| Variable | Rôle |
|---|---|
| `AIFFEL_DEMO=1` | active l'extension |
| `DEMO_FOURMY_URL` | Fourmy de la démo (défaut `https://demo.fourmy.org`) |
| `FOURMY_DEMO_API_KEY` | clé `fmy_…` de Duke, la même que celle du chargeur de Fourmy (obligatoire) |
| `AIFFEL_DEMO_VISITOR_KEY` | clé du HMAC qui pseudonymise les visiteurs dans le journal |

Ce qu'elle ajoute (lots W3.2 et W3.3) :

- outils `fourmy_<nom>` (MCP de Fourmy, schémas figés dans `fourmy_tools.json`, régénérés par
  `python -m aiffel_demo.sync_tools`), pour la ferme de démo seulement ; `fourmy_proposer_intervention`
  dépose une proposition que le responsable valide dans Fourmy ;
- journal des échanges (`demo_turns`, `demo_tool_calls`) par les crochets `on_turn` et
  `on_tool_call` du cœur ; tables `demo_state`, `demo_budget_days`, `demo_exports` ;
- ligne « Fourmy : connecté » dans le contexte du prompt de la ferme de démo.

Développement :

```bash
uv pip install -e extensions/aiffel-demo
uv run --no-sync pytest -q extensions/aiffel-demo/tests
# avec une démo Fourmy locale chargée (node dist/cli/demo-load.js --path ../demo-data) :
FOURMY_DEMO_TEST_URL=http://127.0.0.1:3000 FOURMY_DEMO_API_KEY=fmy_… uv run --no-sync pytest -q extensions/aiffel-demo/tests
```
