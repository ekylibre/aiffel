"""Visiteurs de la démo (lot W3.5) : pas d'appairage, un utilisateur par identité de canal.

Au premier message, l'identité (Telegram ou chat web) reçoit l'avertissement (A6, N6) et devient
un « Visiteur NNNN », salarié de la ferme de démo, sans droit de valider. Sa question n'est pas
traitée : il la renvoie après avoir lu l'avertissement. Les visiteurs sont supprimés à chaque
rechargement (``demo_visitors``) : ils reverront l'avertissement le lendemain.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.channels.base import InboundMessage, OutboundMessage
from aiffel.channels.dispatcher import Caller
from aiffel.db.models import ChannelIdentity, Membership, User
from aiffel.db.session import farm_session, global_session
from aiffel_demo.journal import DemoState

NOT_READY = "La démo est en cours de chargement : réessayez dans quelques minutes."
RETENTION = (
    "⚠️ Démo publique : vos questions et les réponses de Duke sont visibles des autres visiteurs "
    "(fil public, sans votre nom), conservées 12 mois pour améliorer l'assistant, puis effacées. "
    "N'y mettez aucune donnée personnelle. Les données de la ferme sont fictives et remises à "
    "zéro chaque nuit."
)
ASK = "Posez maintenant votre question, par exemple : « Qu'a-t-on semé sur le Petit champ ? »"


def warning(welcome: str | None, contact: str | None) -> str:
    parts = [welcome or "Bonjour, je suis Duke, l'assistant du GAEC JOULIN.", RETENTION]
    if contact:
        parts.append(f"Contact : {contact}")
    parts.append(ASK)
    return "\n\n".join(parts)


class Visitors:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        state: DemoState,
        contact: str | None = None,
    ) -> None:
        self.sessions = sessions
        self.state = state
        self.contact = contact

    async def enroll(self, identity_id: uuid.UUID, channel: str) -> uuid.UUID | None:
        """Rattache l'identité à un nouveau visiteur de la ferme de démo ; ``None`` sans démo."""
        farm_id = await self.state.farm_id()
        if farm_id is None:
            return None
        async with farm_session(self.sessions, farm_id) as session:
            identity = await session.get(ChannelIdentity, identity_id, with_for_update=True)
            if identity is None:
                return None
            if identity.user_id is not None:  # deux premiers messages simultanés
                return identity.user_id
            user = User(display_name=f"Visiteur {secrets.randbelow(9000) + 1000}")
            session.add(user)
            await session.flush()
            session.add(Membership(farm_id=farm_id, user_id=user.id, role="worker"))
            identity.user_id, identity.paired_at = user.id, datetime.now(UTC)
            await session.execute(
                text("INSERT INTO aiffel.demo_visitors (user_id, channel) VALUES (:u, :c)"),
                {"u": user.id, "c": channel[:20]},
            )
            return user.id

    async def on_unpaired(
        self, caller: Caller, message: InboundMessage
    ) -> list[OutboundMessage] | None:
        if await self.enroll(caller.identity_id, message.channel) is None:
            return [OutboundMessage(text=NOT_READY)]
        values = await self.state.values()
        return [OutboundMessage(text=warning(values.get("welcome"), self.contact))]

    @staticmethod
    async def reset(session: AsyncSession) -> int:
        """Supprime les visiteurs (identités et adhésions suivent) ; appelé par le chargeur."""
        result = await session.execute(
            text("DELETE FROM aiffel.users WHERE id IN (SELECT user_id FROM aiffel.demo_visitors)")
        )
        return int(getattr(result, "rowcount", 0) or 0)


async def visitor_count(sessions: async_sessionmaker[AsyncSession]) -> int:
    async with global_session(sessions) as session:
        return int(await session.scalar(text("SELECT count(*) FROM aiffel.demo_visitors")) or 0)
