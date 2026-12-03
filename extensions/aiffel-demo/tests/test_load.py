"""Chargement de la démo dans Aiffel : création, remise à zéro idempotente, vérifications."""

import uuid
from pathlib import Path
from typing import Any

from aiffel_demo.bundle import read_bundle
from aiffel_demo.journal import DemoState
from aiffel_demo.load import load_demo
from bundles import FARM_ID, write_bundle
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.db.models import AuditLog, Conversation, Farm, Membership, User
from aiffel.db.session import farm_session, global_session
from aiffel.vault import Keyring

Sessions = async_sessionmaker[AsyncSession]
FARM = uuid.UUID(FARM_ID)


async def fourmy(name: str, args: dict[str, Any]) -> Any:
    return {"fermes": [{"nom": "GAEC JOULIN"}]}


async def broken(name: str, args: dict[str, Any]) -> Any:
    raise RuntimeError("Lyvre injoignable")


async def _count(sessions: Sessions, model: Any) -> int:
    async with farm_session(sessions, FARM) as session:
        return int(await session.scalar(select(func.count()).select_from(model)) or 0)


async def test_load_creates_then_resets_the_demo_farm(
    app_sessions: Sessions, keyring: Keyring, tmp_path: Path
) -> None:
    state = DemoState(app_sessions)
    bundle = read_bundle(write_bundle(tmp_path))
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
    async with global_session(app_sessions) as session:
        assert await session.get(User, visitor.id) is not None
