"""Chargement de la démo dans Aiffel : création, remise à zéro idempotente, raccordement Fourmy."""

import os
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from aiffel_demo.bundle import fetch_bundle, read_bundle
from aiffel_demo.journal import DemoState
from aiffel_demo.load import LOADER_NAME, DemoFourmy, load_demo
from bundles import FARM_ID, write_bundle
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.db.models import AuditLog, Connection, Conversation, Farm, Membership, User
from aiffel.db.session import farm_session, global_session
from aiffel.fourmy import FourmyService
from aiffel.vault import Keyring, SecretValue
from tests.fake_fourmy import FOURMY_KEY, FOURMY_URL, FakeFourmy, public_dns

Sessions = async_sessionmaker[AsyncSession]
FARM = uuid.UUID(FARM_ID)


async def broken(name: str, args: dict[str, Any]) -> Any:
    raise RuntimeError("Lyvre injoignable")


def _fourmy(sessions: Sessions, keyring: Keyring, fake: FakeFourmy, key: str) -> DemoFourmy:
    service = FourmyService(sessions, keyring, http_factory=fake.http, resolve=public_dns)
    return DemoFourmy(service, FOURMY_URL, SecretValue(key))


async def _count(sessions: Sessions, model: Any) -> int:
    async with farm_session(sessions, FARM) as session:
        return int(await session.scalar(select(func.count()).select_from(model)) or 0)


async def test_load_creates_then_resets_the_demo_farm(
    app_sessions: Sessions, keyring: Keyring, tmp_path: Path
) -> None:
    state = DemoState(app_sessions)
    bundle = read_bundle(write_bundle(tmp_path))
    fake = FakeFourmy(farm_name="GAEC JOULIN")
    fourmy = _fourmy(app_sessions, keyring, fake, FOURMY_KEY)
    first = await load_demo(app_sessions, keyring, state, bundle, fourmy=fourmy, lyvre=broken)
    assert first.created and first.farm_id == FARM
    assert first.checks == {"fourmy": "ok", "lyvre": "erreur : Lyvre injoignable"}
    assert await state.farm_id() == FARM and await state.dataset_version() == "2026.12.0"

    async with farm_session(app_sessions, FARM) as session:
        visitor = User(display_name="Visiteur 1234")
        session.add(visitor)
        await session.flush()
        session.add(Membership(farm_id=FARM, user_id=visitor.id, role="worker"))
        session.add(Conversation(farm_id=FARM, user_id=visitor.id, channel="telegram"))

    second = await load_demo(app_sessions, keyring, state, bundle)
    assert not second.created and second.checks == {}
    assert await _count(app_sessions, Conversation) == 0
    assert await _count(app_sessions, Membership) == 0
    async with farm_session(app_sessions, FARM) as session:
        farm = await session.get(Farm, FARM)
        actions = list(await session.scalars(select(AuditLog.action)))
    assert farm is not None and farm.name == "GAEC JOULIN"
    assert farm.settings["llm"] == {"model": "haiku"}  # Claude Haiku 5.5, comme avec /modele
    assert actions.count("demo.reloaded") >= 2  # journal d'audit jamais effacé
    assert actions.count("connection.created") == 1
    async with global_session(app_sessions) as session:
        assert await session.get(User, visitor.id) is not None


async def test_load_connects_the_demo_farm_through_the_core_connector(
    app_sessions: Sessions, keyring: Keyring, tmp_path: Path
) -> None:
    state = DemoState(app_sessions)
    bundle = read_bundle(write_bundle(tmp_path))
    fake = FakeFourmy(farm_name="GAEC JOULIN")
    fourmy = _fourmy(app_sessions, keyring, fake, FOURMY_KEY)
    await load_demo(app_sessions, keyring, state, bundle, fourmy=fourmy)
    access = await fourmy.service.access(FARM)
    assert access is not None and "fourmy_parcelles" not in access.tools
    assert "parcelles" in access.tools and "proposer_intervention" in access.tools

    # Clé refusée pendant un tour, puis rechargement : la connexion redevient active, au nom
    # du même utilisateur technique (jamais un visiteur).
    async with farm_session(app_sessions, FARM) as session:
        connection = await session.scalar(select(Connection))
        assert connection is not None
        connection.status = "needs_reconnect"
        loader = connection.user_id
    await load_demo(app_sessions, keyring, state, bundle, fourmy=fourmy)
    async with farm_session(app_sessions, FARM) as session:
        connections = list(await session.scalars(select(Connection)))
        user = await session.get(User, loader)
    assert [(c.status, c.user_id) for c in connections] == [("active", loader)]
    assert user is not None and user.display_name == LOADER_NAME


async def test_load_reports_a_refused_key_without_failing(
    app_sessions: Sessions, keyring: Keyring, tmp_path: Path
) -> None:
    bundle = read_bundle(write_bundle(tmp_path))
    fake = FakeFourmy(farm_name="GAEC JOULIN")
    wrong = _fourmy(app_sessions, keyring, fake, "fmy_wrong_0123456789abcdef")
    result = await load_demo(app_sessions, keyring, DemoState(app_sessions), bundle, fourmy=wrong)
    assert result.checks["fourmy"].startswith("erreur : ")
    assert FOURMY_KEY not in result.checks["fourmy"] and "fmy_wrong" not in result.checks["fourmy"]

    other = _fourmy(app_sessions, keyring, FakeFourmy(farm_name="Autre ferme"), FOURMY_KEY)
    result = await load_demo(app_sessions, keyring, DemoState(app_sessions), bundle, fourmy=other)
    assert result.checks["fourmy"] == "raccordé, mais la clé ouvre la ferme « Autre ferme »"


@pytest.mark.skipif(
    os.environ.get("AIFFEL_DEMO_DATA_LATEST") != "1",
    reason="CI « demo-data » seulement : télécharge la dernière version publiée de demo-data",
)
async def test_latest_demo_data_release_loads(
    app_sessions: Sessions, keyring: Keyring, tmp_path: Path
) -> None:
    """Démos, lot D2 (M-2) : la dernière version publiée de ekylibre/demo-data se charge dans Aiffel
    (sans Fourmy ni Lyvre : leur chargement est vérifié dans leur propre CI). Le chargeur d'Aiffel
    ne dépend pas de la date du jour : un seul chargement suffit."""
    async with httpx.AsyncClient() as http:
        bundle = await fetch_bundle(http, "ekylibre/demo-data", "latest", tmp_path / "cache")
    state = DemoState(app_sessions)
    result = await load_demo(app_sessions, keyring, state, bundle)
    assert result.farm_name == bundle.farm["farm"]["name"]
    assert await state.dataset_version() == bundle.version
    people = [m for m in bundle.farm.get("memory", []) if str(m.get("ref", "")).startswith("PERS-")]
    assert people, "aucune personne dans la mémoire de la ferme"
