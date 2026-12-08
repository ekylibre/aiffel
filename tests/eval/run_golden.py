"""Pose les questions de ``golden.yaml`` à Duke avec un vrai modèle (coûte des appels à l'API).

    uv run python -m tests.eval.run_golden
    uv run python -m tests.eval.run_golden --model claude-haiku-5-5 --only hve registre
    uv run python -m tests.eval.run_golden --no-lexicon

Rapport Markdown dans ``tests/eval/reports/`` ; code de sortie 1 si un cas échoue. Rien n'est
écrit nulle part : Fourmy est simulé (``golden.EvalFourmy``).
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime
from pathlib import Path

from aiffel.app.container import make_provider
from aiffel.connectors.lexicon.client import LexiconClient
from aiffel.logging import configure_logging
from aiffel.orchestrator.agent import Orchestrator
from aiffel.orchestrator.runtime import AgentRuntime
from aiffel.settings import Settings
from aiffel.tools.catalog import phase1_tools
from aiffel.tools.registry import ToolGateway
from tests.eval.golden import load_cases, report, run_case

REPORTS = Path(__file__).resolve().parent / "reports"


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=None, help="par défaut AIFFEL_LLM_MODEL")
    parser.add_argument("--effort", default=None, help="par défaut AIFFEL_LLM_EFFORT")
    parser.add_argument("--only", nargs="*", help="identifiants de cas")
    parser.add_argument("--no-lexicon", action="store_true", help="sans le MCP public Lexicon")
    args = parser.parse_args()
    settings = Settings()
    configure_logging("WARNING")
    model = args.model or settings.llm_model
    provider = make_provider(settings, model, args.effort or settings.llm_effort)
    if provider is None:
        raise SystemExit(f"Clé d'API manquante pour {settings.llm_provider} dans .env")
    lexicon = None if args.no_lexicon else LexiconClient(settings.lexicon_mcp_url)
    runtime = AgentRuntime.load()
    cases = [c for c in load_cases() if not args.only or c.id in args.only]
    outcomes = []
    for case in cases:
        orchestrator = Orchestrator(
            None,  # type: ignore[arg-type]  # pas de base : ni historique ni mémoire
            None,  # type: ignore[arg-type]
            provider,
            ToolGateway(phase1_tools()),
            runtime,
            lexicon=lexicon,
            max_iterations=settings.agent_max_iterations,
            model_label=model,
        )
        outcome = await run_case(orchestrator, case, model=model, lexicon=lexicon)
        outcomes.append(outcome)
        mark = "✓" if outcome.passed else "✗"
        print(
            f"{mark} {outcome.latency_s:5.1f}s ${outcome.cost_usd:.4f}  {case.id} : "
            f"{outcome.reason}"
        )
    passed = sum(o.passed for o in outcomes)
    REPORTS.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = REPORTS / f"golden-{stamp}-{model.replace('/', '_')}.md"
    path.write_text(report(outcomes, model), encoding="utf-8")
    print(f"\n{passed}/{len(outcomes)} cas avec les bons outils ; rapport : {path}")
    return 0 if passed == len(outcomes) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
