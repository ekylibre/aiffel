"""Chargement de la démo dans Aiffel (lot W3.4, conception §8.7) : idempotent, en une transaction.

La ferme d'Aiffel porte l'identifiant de la ferme Fourmy du jeu (``farm.uuid``) : elle est créée
au premier chargement, puis remise à zéro à chaque chargement (conversations et messages,
propositions en attente, mémoire, visiteurs et leurs identités de canal). Le journal d'audit n'est jamais
effacé : le rechargement y est inscrit. Fourmy et Lyvre sont lus par les outils de l'extension
avec les clés de l'environnement : aucune connexion ni secret n'est enregistré dans le coffre.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.db import audit
from aiffel.db.models import Conversation, Farm, FarmMemory, Membership, PendingAction
from aiffel.db.session import farm_session
from aiffel.vault import Keyring
from aiffel.vault.crypto import new_wrapped_data_key
from aiffel_demo.bundle import DemoBundle
from aiffel_demo.journal import DemoState
from aiffel_demo.visitors import Visitors

Caller = Callable[[str, dict[str, Any]], Awaitable[Any]]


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
    fourmy: Caller | None = None,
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
        for model in (PendingAction, Conversation, FarmMemory, Membership):
            await session.execute(delete(model).where(model.farm_id == farm_id))
        # Visiteurs (utilisateurs, identités de canal) : ils reverront l'avertissement.
        visitors = await Visitors.reset(session)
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
    # Vérification : les deux sources répondent avec la clé de Duke (sans bloquer le chargement).
    if fourmy is not None:
        result.checks["fourmy"] = await _check(fourmy, "fermes", name)
    if lyvre is not None:
        result.checks["lyvre"] = await _check(lyvre, "get_context", None)
    return result


async def _check(call: Caller, tool: str, expected: str | None) -> str:
    try:
        data = await call(tool, {})
    except Exception as exc:
        return f"erreur : {str(exc)[:200] or type(exc).__name__}"
    if expected is not None and expected not in str(data):
        return f"répond, mais sans la ferme « {expected} »"
    return "ok"
