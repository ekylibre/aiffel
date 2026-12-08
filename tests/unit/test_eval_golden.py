"""Banc de Duke (F4) : cas bien formés, juge, faux Fourmy complet, contenu d'agent cohérent."""

import re
from typing import Any

import pytest

from aiffel.connectors.fourmy.client import TOOL_SCHEMAS
from aiffel.orchestrator.agent import Orchestrator
from aiffel.orchestrator.runtime import AgentRuntime
from aiffel.tools.catalog import phase1_tools
from aiffel.tools.registry import ToolGateway
from tests.eval.golden import Case, EvalFourmy, judge, load_cases, run_case
from tests.integration.test_orchestrator import ScriptedProvider, final, tool_turn

LEXICON = {"lexicon_search_phytosanitary_products"}  # outils Lexicon : MCP, hors catalogue


def _names() -> set[str]:
    return {spec.name for spec in phase1_tools()} | LEXICON


def test_cases_are_well_formed() -> None:
    cases = load_cases()
    assert len(cases) == 19 and len({c.id for c in cases}) == 19
    for case in cases:
        assert set(case.any) | set(case.forbid) <= _names(), case.id
        assert case.any or case.forbid or case.none, case.id


def test_judge() -> None:
    case = Case("x", "?", any=["fourmy_stock"], forbid=["fourmy_proposer_intervention"])
    assert judge(case, ["load_skill", "fourmy_stock"]) == (True, "ok")
    assert not judge(case, ["fourmy_parcelles"])[0]
    assert not judge(case, ["fourmy_stock", "fourmy_proposer_intervention"])[0]
    quiet = Case("y", "?", none=True)
    assert judge(quiet, ["load_skill", "calc_somme"])[0]
    assert not judge(quiet, ["fourmy_parcelles"])[0]


REQUIRED: dict[str, dict[str, Any]] = {
    "controles_certification": {"type": "hve"},
    "detail_intervention": {"id": "i-203"},
    "fiche_parcelle": {"parcelle": "Petit champ"},
    "proposer_intervention": {"type": "semis", "parcelles": ["Bousseau"], "debut": "2026-06-14"},
}


@pytest.mark.parametrize("name", sorted(set(TOOL_SCHEMAS) - {"fermes"}))
async def test_eval_fourmy_answers_every_exposed_tool(name: str) -> None:
    data = await EvalFourmy().call(name, REQUIRED.get(name, {}))
    assert isinstance(data, dict) and data


async def test_eval_fourmy_filters_like_fourmy() -> None:
    fourmy = EvalFourmy()
    spring = await fourmy.call(
        "interventions_periode", {"activite": "blé", "du": "2026-03-01", "au": "2026-05-31"}
    )
    assert [i["id"] for i in spring["interventions"]] == ["i-201", "i-202"]
    engrais = await fourmy.call("stock", {"famille": "engrais"})
    assert {a["nom"] for a in engrais["articles"]} == {"Ammonitrate 27", "Urée 46"}
    await fourmy.call("proposer_intervention", REQUIRED["proposer_intervention"])
    states = await fourmy.call("etat_propositions", {})
    assert states["total"] == 2  # la proposition de la semaine dernière, puis la nouvelle


def test_core_content_only_names_tools_that_exist() -> None:
    runtime = AgentRuntime.load()
    texts = [runtime.stable_prompt(), *(s.body for s in runtime.skills.values())]
    pattern = r"`((?:fourmy|ekylibre|lyvre|calc|memoire|plantnet)_[a-z_]+)`"
    cited = set(re.findall(pattern, "\n".join(texts)))
    assert cited and cited <= _names(), cited - _names()
    assert {"verifier-conformite", "consulter-donnees"} <= runtime.skills.keys()
    assert "Fourmy" in runtime.skills["consulter-donnees"].description


async def test_run_case_goes_through_the_real_gateway() -> None:
    provider = ScriptedProvider(
        tool_turn(("fourmy_stock", {"famille": "engrais"})),
        final("3,5 t d'ammonitrate.\nSource : Fourmy"),
    )
    orchestrator = Orchestrator(
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        provider,
        ToolGateway(phase1_tools()),
        AgentRuntime.load(),
        model_label="test",
    )
    case = Case("stock", "Que reste-t-il en engrais ?", any=["fourmy_stock"])
    outcome = await run_case(orchestrator, case, model="claude-haiku-5-5")
    assert outcome.passed and outcome.tools == ["fourmy_stock"]
    assert "Source : Fourmy" in outcome.answer and outcome.cost_usd > 0
    # Les outils Fourmy offerts au modèle sont ceux du cœur (Ekylibre retiré au lot F6).
    offered = {t["name"] for t in provider.calls[0]["tools"]}
    assert "fourmy_proposer_intervention" in offered and not any(
        n.startswith("ekylibre_") for n in offered
    )
