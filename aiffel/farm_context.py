"""Contexte de ferme d'un utilisateur appairé : sa ferme et son rôle."""

import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.db.session import global_session
from aiffel.vault import Keyring


@dataclass(frozen=True)
class FarmRef:
    farm_id: uuid.UUID
    name: str
    role: str


@dataclass
class FarmContextService:
    sessions: async_sessionmaker[AsyncSession]
    keyring: Keyring

    async def farm_of(self, user_id: uuid.UUID) -> FarmRef | None:
        """Ferme de l'utilisateur (la plus ancienne s'il en a plusieurs)."""
        async with global_session(self.sessions) as session:
            row = (
                await session.execute(
                    text("SELECT * FROM aiffel.farms_of_user(:u) LIMIT 1"), {"u": user_id}
                )
            ).first()
        if row is None:
            return None
        return FarmRef(row.farm_id, row.farm_name, row.role)
