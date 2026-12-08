"""Persona de la démo : chargée par-dessus Duke du cœur, outils cités existants."""

import re
import uuid

from aiffel_demo.extension import RUNTIME_DIR
from aiffel_demo.golden import Case, judge, load_cases
from aiffel_demo.lyvre import lyvre_demo_tools

from aiffel.orchestrator.runtime import AgentRuntime
from aiffel.tools.catalog import phase1_tools
from aiffel.tools.fourmy import fourmy_tools


async def _none(*_: object) -> uuid.UUID | None:
    return None


def _tool_names() -> set[str]:
    specs = [
        *phase1_tools(),
        *fourmy_tools(),
        *lyvre_demo_tools(_none, _none),  # type: ignore[arg-type]
    ]
    return {spec.name for spec in specs}


def test_duke_replaces_the_core_assistant() -> None:
    runtime = AgentRuntime.load(overlays=[RUNTIME_DIR])
    prompt = runtime.stable_prompt()
    assert runtime.agent.body.startswith("Tu es Duke") and "GAEC JOULIN" in runtime.agent.body
    assert "remise à zéro chaque nuit" in prompt and "ekylibre_" not in prompt
    # Savoir-faire du cœur (Fourmy depuis F4) ; la démo ne remplace que la compta.
    assert {"expliquer-terme", "verifier-conformite", "consulter-donnees"} <= runtime.skills.keys()
    assert "Fourmy" in runtime.skills["consulter-donnees"].description
    assert "tous les visiteurs" in runtime.skills["consulter-compta"].body


def test_demo_content_only_names_tools_that_exist() -> None:
    runtime = AgentRuntime.load(overlays=[RUNTIME_DIR])
    texts = [runtime.stable_prompt(), *(s.body for s in runtime.skills.values())]
    cited = set(re.findall(r"`((?:fourmy|lyvre|calc|memoire|plantnet)_[a-z_]+)`", "\n".join(texts)))
    cited |= {"lexicon_search_phytosanitary_products"}
    names = _tool_names() | {"lexicon_search_phytosanitary_products"}  # outils Lexicon : MCP
    assert cited and cited <= names, cited - names


def test_golden_questions_are_well_formed() -> None:
    cases = load_cases()
    assert len(cases) == 21 and len({c.id for c in cases}) == 21
    names = _tool_names() | {"lexicon_search_phytosanitary_products"}
    for case in cases:
        assert set(case.any) | set(case.forbid) <= names, case.id


def test_judge() -> None:
    case = Case("x", "?", any=["fourmy_stock"], forbid=["fourmy_proposer_intervention"])
    assert judge(case, ["load_skill", "fourmy_stock"]) == (True, "ok")
    assert not judge(case, ["fourmy_parcelles"])[0]
    assert not judge(case, ["fourmy_stock", "fourmy_proposer_intervention"])[0]
    quiet = Case("y", "?", none=True)
    assert judge(quiet, ["load_skill", "calc_somme"])[0]
    assert not judge(quiet, ["fourmy_parcelles"])[0]


def test_empty_variables_mean_unset(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from aiffel_demo.settings import DemoSettings

    for name in ("LYVRE_DEMO_SERVICE_KEY", "AIFFEL_S3_ENDPOINT", "AIFFEL_DEMO_CONTACT"):
        monkeypatch.setenv(name, "")
    settings = DemoSettings()
    assert settings.lyvre_demo_service_key is None and settings.aiffel_s3_endpoint is None
    assert settings.aiffel_demo_contact == "https://ekylibre.com"
