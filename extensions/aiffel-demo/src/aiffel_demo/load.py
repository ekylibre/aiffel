"""Chargement de la démo dans Aiffel (lot W3.4, conception §8.7) : idempotent, en une transaction.

La ferme d'Aiffel porte l'identifiant de la ferme Fourmy du jeu (``farm.uuid``) : elle est créée
au premier chargement, puis remise à zéro à chaque chargement (conversations et messages,
propositions déposées, mémoire, visiteurs et leurs identités de canal). Le journal d'audit n'est jamais
effacé : le rechargement y est inscrit.

Fourmy passe par le connecteur du cœur (F4) : le chargeur enregistre la clé de Duke
(``FOURMY_DEMO_API_KEY``) comme connexion Fourmy de la ferme de démo, avec
``FourmyService.connect`` (clé vérifiée chez Fourmy, chiffrée dans le coffre). La connexion est
au nom d'un utilisateur technique du chargeur, jamais d'un visiteur. Lyvre reste lu par les
outils de l'extension avec la clé de service de la démo.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.db import audit
from aiffel.db.models import Conversation, Deposit, Farm, FarmMemory, Membership, User
from aiffel.db.session import farm_session
from aiffel.fourmy import FourmyConnectError, FourmyService
from aiffel.vault import Keyring, SecretValue
from aiffel.vault.crypto import new_wrapped_data_key
from aiffel_demo.bundle import DemoBundle
from aiffel_demo.journal import DemoState
from aiffel_demo.visitors import Visitors

Caller = Callable[[str, dict[str, Any]], Awaitable[Any]]
# Utilisateur technique au nom duquel la connexion Fourmy de la démo est enregistrée.
LOADER_KEY = "loader_user_id"
LOADER_NAME = "Chargeur de la démo"


@dataclass(frozen=True)
class DemoFourmy:
    """Fourmy de la démo : connecteur du cœur, adresse et clé de Duke (environnement)."""

    service: FourmyService
    url: str
    key: SecretValue


@dataclass
class LoadResult:
    ref: str
    version: str
    farm_id: uuid.UUID
    farm_name: str
    created: bool
    loaded_at: datetime
    checks: dict[str, str] = field(default_factory=dict)


async def load_demo(
    sessions: async_sessionmaker[AsyncSession],
    keyring: Keyring,
    state: DemoState,
    bundle: DemoBundle,
    *,
    fourmy: DemoFourmy | None = None,
    lyvre: Caller | None = None,
    llm_model: str = "haiku",
) -> LoadResult:
    spec = bundle.farm["farm"]
    farm_id = uuid.UUID(str(spec["uuid"]))
    name = str(spec["name"])[:200]
    now = datetime.now(UTC)

    async with farm_session(sessions, farm_id) as session:
        farm = await session.get(Farm, farm_id)
        created = farm is None
        if farm is None:
            farm = Farm(id=farm_id, name=name, data_key_enc=new_wrapped_data_key(keyring, farm_id))
            session.add(farm)
            await session.flush()
        else:
            farm.name = name
        # Modèle de la démo, choisi comme avec /modele (les visiteurs, salariés, n'y touchent pas).
        # Nouveau dictionnaire : la colonne JSONB n'est pas suivie en profondeur.
        farm.settings = {**(farm.settings or {}), "llm": {"model": llm_model}}
        # Remise à zéro (les messages suivent leurs conversations).
        for model in (Deposit, Conversation, FarmMemory, Membership):
            await session.execute(delete(model).where(model.farm_id == farm_id))
        # Visiteurs (utilisateurs, identités de canal) : ils reverront l'avertissement.
        visitors = await Visitors.reset(session)
        loader = await _loader(session, state)
        await audit.append(
            session,
            farm_id,
            "demo.reloaded",
            target=f"demo-data:{bundle.version}",
            details={"ref": bundle.ref, "farm_created": created, "visitors": visitors},
        )
        await state.set(
            session,
            farm_id=str(farm_id),
            dataset_version=bundle.version,
            dataset_ref=bundle.ref,
            loaded_at=now.isoformat(),
            welcome=str(bundle.farm.get("welcome") or ""),
        )

    result = LoadResult(bundle.ref, bundle.version, farm_id, name, created, now)
    # Raccordement de Fourmy et vérification de Lyvre (sans bloquer le chargement).
    if fourmy is not None:
        result.checks["fourmy"] = await _connect_fourmy(fourmy, farm_id, loader, name)
    if lyvre is not None:
        result.checks["lyvre"] = await _check(lyvre, "get_context", None)
    return result


async def _loader(session: AsyncSession, state: DemoState) -> uuid.UUID:
    """Utilisateur technique du chargeur (créé au premier chargement, gardé ensuite)."""
    value = await session.scalar(
        text("SELECT value FROM aiffel.demo_state WHERE key = :k"), {"k": LOADER_KEY}
    )
    if value and await session.get(User, uuid.UUID(str(value))) is not None:
        return uuid.UUID(str(value))
    user = User(display_name=LOADER_NAME)
    session.add(user)
    await session.flush()
    await state.set(session, **{LOADER_KEY: str(user.id)})
    return user.id


async def _connect_fourmy(
    fourmy: DemoFourmy, farm_id: uuid.UUID, loader: uuid.UUID, name: str
) -> str:
    """Connexion Fourmy de la ferme de démo (remplace la précédente, remet ``active``)."""
    try:
        account = await fourmy.service.connect(farm_id, loader, fourmy.url, fourmy.key)
    except FourmyConnectError as exc:
        return f"erreur : {str(exc)[:200]}"
    if account.farm_name != name:
        return f"raccordé, mais la clé ouvre la ferme « {account.farm_name} »"
    return "ok"


async def _check(call: Caller, tool: str, expected: str | None) -> str:
    try:
        data = await call(tool, {})
    except Exception as exc:
        return f"erreur : {str(exc)[:200] or type(exc).__name__}"
    if expected is not None and expected not in str(data):
        return f"répond, mais sans la ferme « {expected} »"
    return "ok"
