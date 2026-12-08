"""BLOQUANT (ADR-12) : Aiffel n'écrit dans un logiciel tiers que par les dépôts de la liste fermée.

Un dépôt est une proposition (Fourmy) ou un brouillon (Lyvre) que le responsable valide dans le
logiciel cible. Ce test remplace ``test_validated_writes`` (validation dans Aiffel, retirée en F3).
"""

import ast
import uuid
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from aiffel.connectors.ekylibre.client import EkylibreClient
from aiffel.connectors.fourmy.client import CALLABLE_TOOLS as FOURMY_CALLABLE
from aiffel.connectors.fourmy.client import READ_TOOLS as FOURMY_READS
from aiffel.connectors.lyvre.client import CALLABLE_TOOLS as LYVRE_CALLABLE
from aiffel.connectors.lyvre.client import READ_TOOLS as LYVRE_READS
from aiffel.tools.catalog import phase1_tools
from aiffel.tools.deposits import DEPOSITS, deposit_tools
from aiffel.tools.registry import (
    ToolConfigurationError,
    ToolContext,
    ToolGateway,
    ToolOutput,
    ToolSpec,
)

ROOT = Path(__file__).resolve().parents[2] / "aiffel"


async def _noop(_ctx: ToolContext, _args: Any) -> ToolOutput:
    return ToolOutput({}, "test")


def _spec(**fields: Any) -> ToolSpec:
    return ToolSpec(
        name="outil_test",
        description="test",
        input_schema={"type": "object", "properties": {}},
        handler=_noop,
        **fields,
    )


def test_clients_open_only_reads_and_listed_deposits() -> None:
    assert FOURMY_READS | deposit_tools("fourmy") == FOURMY_CALLABLE
    assert deposit_tools("fourmy") == {"proposer_intervention"}
    # Lyvre (F5) : lectures et brouillons listés ; le dépôt de pièce passe par ``upload_file``.
    assert not LYVRE_READS & deposit_tools("lyvre")
    assert LYVRE_READS | (deposit_tools("lyvre") - {"upload_file"}) == LYVRE_CALLABLE
    assert {connector for connector, _ in DEPOSITS} == {"fourmy", "lyvre"}


def test_literal_remote_tool_names_are_reads_or_deposits() -> None:
    """Tout nom d'outil distant écrit en clair dans le code est une lecture ou un dépôt listé."""
    allowed = FOURMY_CALLABLE | LYVRE_CALLABLE
    offenders = []
    for path in ROOT.rglob("*.py"):
        if "telegram" in path.parts:  # méthodes de l'API Bot, pas des outils
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "call"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and node.args[0].value not in allowed
            ):
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno} {node.args[0].value}")
    assert offenders == []


@pytest.mark.parametrize(
    "fields",
    [
        {"access": "propose"},
        {"access": "propose", "deposit": ("fourmy", "creer_intervention")},
        {"access": "propose", "deposit": ("ekylibre", "interventions")},
        {"access": "read", "deposit": ("fourmy", "proposer_intervention")},
        {"access": "local", "deposit": ("fourmy", "proposer_intervention")},
    ],
)
def test_the_gateway_refuses_an_unlisted_deposit_at_startup(fields: dict[str, Any]) -> None:
    with pytest.raises(ToolConfigurationError):
        ToolGateway([_spec(**fields)])


def test_every_core_deposit_is_listed() -> None:
    tools = phase1_tools()
    ToolGateway(tools)  # ne lève pas
    deposits = {t.deposit for t in tools if t.access == "propose"}
    assert deposits == DEPOSITS  # chaque dépôt listé a son outil, et aucun autre
    assert not [t.name for t in tools if t.access == "write"]


async def test_an_injected_write_tool_is_unknown_to_the_gateway() -> None:
    gateway = ToolGateway(phase1_tools())
    ctx = ToolContext(
        farm_id=uuid.uuid4(),
        farm_name="GAEC",
        role="owner",
        user_id=uuid.uuid4(),
        today=date(2026, 12, 8),
    )
    for name in ("fourmy_creer_intervention", "ekylibre_create_intervention", "http_post"):
        result = await gateway.execute(ctx, name, {"url": "https://fourmy.test"})
        assert result.is_error


def test_no_code_path_from_the_agent_to_an_ekylibre_write() -> None:
    """Le client Ekylibre ne fait que lire (lots F3 à F6) ; l'agent ne fait aucun POST."""
    assert not [name for name in vars(EkylibreClient) if name.startswith(("create", "update"))]
    for forbidden in ("orchestrator", "tools"):
        for path in (ROOT / forbidden).rglob("*.py"):
            assert ".post(" not in path.read_text(), f"{path} ne doit pas faire de POST"
