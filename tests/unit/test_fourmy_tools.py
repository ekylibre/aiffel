"""Outils Fourmy de l'agent (F1) : lecture seule, filtrés par les outils ouverts à la clé."""

import json
import uuid
from datetime import date
from typing import Any

from aiffel.connectors.fourmy.client import FourmyAuthError, FourmyError
from aiffel.tools.catalog import phase1_tools
from aiffel.tools.fourmy import FOURMY_REFUSED, fourmy_tools
from aiffel.tools.registry import ToolContext, ToolGateway


class Recorder:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.error = error

    async def call(self, name: str, arguments: dict[str, Any]) -> Any:
        self.calls.append((name, arguments))
        if self.error is not None:
            raise self.error
        return {"parcelles": [{"nom": "Petit champ"}]}


def _ctx(fourmy: Recorder | None, tools: set[str], role: str = "worker") -> ToolContext:
    return ToolContext(
        farm_id=uuid.uuid4(),
        farm_name="GAEC",
        role=role,  # type: ignore[arg-type]
        user_id=uuid.uuid4(),
        today=date(2026, 12, 8),
        fourmy=fourmy,
        fourmy_tools=frozenset(tools),
    )


def test_reads_and_the_single_deposit_are_exposed_without_farm_listing() -> None:
    tools = {t.name: t for t in fourmy_tools()}
    names = set(tools)
    assert {"fourmy_parcelles", "fourmy_stock", "fourmy_chai", "fourmy_registre_phyto"} <= names
    assert {"fourmy_etat_propositions", "fourmy_proposer_intervention"} <= names
    assert "fourmy_fermes" not in names
    propose = tools.pop("fourmy_proposer_intervention")
    assert (propose.access, propose.deposit) == ("propose", ("fourmy", "proposer_intervention"))
    assert all(t.access == "read" and t.deposit is None for t in tools.values())
    assert all(t.requires == "fourmy" for t in fourmy_tools())
    assert names <= {t.name for t in phase1_tools()}


def test_tools_follow_the_key_and_the_connection() -> None:
    gateway = ToolGateway(fourmy_tools())
    open_ = {t.name for t in gateway.available(_ctx(Recorder(), {"parcelles", "stock"}))}
    assert open_ == {"fourmy_parcelles", "fourmy_stock"}
    assert not gateway.available(_ctx(None, {"parcelles"}))


async def test_call_goes_to_fourmy_and_cites_the_source() -> None:
    fourmy = Recorder()
    gateway = ToolGateway(fourmy_tools())
    result = await gateway.execute(
        _ctx(fourmy, {"parcelles"}), "fourmy_parcelles", {"recherche": "Petit"}
    )
    assert not result.is_error and json.loads(result.content)["source"] == "Fourmy"
    assert fourmy.calls == [("parcelles", {"recherche": "Petit"})]
    closed = await gateway.execute(_ctx(fourmy, {"parcelles"}), "fourmy_stock", {})
    assert closed.is_error and len(fourmy.calls) == 1


async def test_refused_key_stops_fourmy_for_the_turn() -> None:
    fourmy = Recorder(FourmyAuthError("clé refusée"))
    ctx = _ctx(fourmy, {"parcelles", "stock"})
    gateway = ToolGateway(fourmy_tools())
    first = await gateway.execute(ctx, "fourmy_parcelles", {})
    assert first.is_error and FOURMY_REFUSED in first.content and ctx.fourmy_refused
    second = await gateway.execute(ctx, "fourmy_stock", {})
    assert second.is_error and len(fourmy.calls) == 1


async def test_business_error_is_shown_to_the_model() -> None:
    gateway = ToolGateway(fourmy_tools())
    ctx = _ctx(Recorder(FourmyError("Parcelle « X » introuvable.")), {"fiche_parcelle"})
    result = await gateway.execute(ctx, "fourmy_fiche_parcelle", {"parcelle": "X"})
    assert result.is_error and "introuvable" in result.content and not ctx.fourmy_refused
