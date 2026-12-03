"""Outils Fourmy de Duke : schémas figés, ferme de démo seulement, erreurs vues par le modèle."""

import json
import os
import uuid
from datetime import date
from typing import Any

import pytest

from aiffel.tools.registry import ToolContext, ToolGateway
from aiffel_demo.fourmy import SCHEMAS, FourmyError, FourmyMcp, fourmy_tools

DEMO = uuid.uuid4()


def _ctx(farm_id: uuid.UUID = DEMO, role: str = "worker") -> ToolContext:
    return ToolContext(
        farm_id=farm_id,
        farm_name="GAEC JOULIN",
        role=role,  # type: ignore[arg-type]
        user_id=uuid.uuid4(),
        today=date(2026, 12, 3),
    )


async def _demo() -> uuid.UUID:
    return DEMO


def test_schemas_have_no_farm_parameter_and_proposals_are_not_reads() -> None:
    assert len(SCHEMAS) == 14
    for name, spec in SCHEMAS.items():
        assert "ferme" not in spec["input_schema"].get("properties", {}), name
    access = {t.name: t.access for t in fourmy_tools(lambda *_: None, _demo)}  # type: ignore[arg-type,return-value]
    assert access["fourmy_proposer_intervention"] == "propose"
    assert {a for n, a in access.items() if n != "fourmy_proposer_intervention"} == {"read"}


async def test_tools_answer_for_the_demo_farm_only() -> None:
    calls: list[tuple[str, dict[str, Any]]] = []

    async def call(name: str, args: dict[str, Any]) -> Any:
        calls.append((name, args))
        if name == "stock":
            raise FourmyError("Cet accès n'ouvre pas le module « Stocks ».")
        return {"parcelles": [{"nom": "Petit champ"}]}

    gateway = ToolGateway(fourmy_tools(call, _demo))
    ok = await gateway.execute(_ctx(), "fourmy_parcelles", {"recherche": "Petit"})
    assert not ok.is_error and json.loads(ok.content)["source"].startswith("Fourmy")
    refused = await gateway.execute(_ctx(), "fourmy_stock", {})
    assert refused.is_error and "module « Stocks »" in refused.content
    elsewhere = await gateway.execute(_ctx(uuid.uuid4()), "fourmy_parcelles", {})
    assert elsewhere.is_error and "démonstration" in elsewhere.content
    assert calls == [("parcelles", {"recherche": "Petit"}), ("stock", {})]


@pytest.mark.skipif(
    not os.environ.get("FOURMY_DEMO_TEST_URL"),
    reason="Fourmy de démo local absent (FOURMY_DEMO_TEST_URL, FOURMY_DEMO_API_KEY)",
)
async def test_against_a_local_fourmy_demo() -> None:
    client = FourmyMcp(os.environ["FOURMY_DEMO_TEST_URL"], os.environ["FOURMY_DEMO_API_KEY"])
    farms = await client.call("fermes", {})
    assert [f["nom"] if "nom" in f else f["name"] for f in farms["fermes"]] == ["GAEC JOULIN"]
    parcels = await client.call("parcelles", {})
    assert parcels  # liste des parcelles de la démo
    with pytest.raises(FourmyError):
        await FourmyMcp(os.environ["FOURMY_DEMO_TEST_URL"], "fmy_mauvaise").call("fermes", {})
